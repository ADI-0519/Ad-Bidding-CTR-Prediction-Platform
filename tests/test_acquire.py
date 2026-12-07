"""Local acceptance tests for spec 005; never download production shards."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from ctr_platform.acquire import Shard, acquire_criteo


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def shard(self, day="2015-02-15", *, label=1, omit=None, numeric=None):
        data = {"label": [label, 0, 1]}
        data.update({f"integer_feature_{n}": [n, None, n + 1] for n in range(1, 14)})
        data.update({f"categorical_feature_{n}": [f"cat{n}", None, "new"] for n in range(1, 27)})
        if numeric is not None:
            data["integer_feature_1"] = [numeric, None, 2.0]
        if omit:
            del data[omit]
        source = self.root / f"{day}.parquet"
        pq.write_table(pa.table(data), source)
        content = source.read_bytes()
        return Shard(
            day,
            f"data/day={day}/part-test.parquet",
            len(content),
            hashlib.sha256(content).hexdigest(),
        ), source

    def run_local(self, shards, rows=2, output_name="out"):
        lookup = {shard.url: source for shard, source in shards}

        def local_open(url, **kwargs):
            return lookup[url].open("rb")

        with (
            patch("ctr_platform.acquire.SHARDS", tuple(item[0] for item in shards)),
            patch("ctr_platform.acquire.urlopen", side_effect=local_open) as opened,
        ):
            path = acquire_criteo(self.root / output_name, rows)
        return path, opened

    def test_canonical_schema_days_nulls_identity_and_provenance(self):
        sources = [self.shard("2015-02-15"), self.shard("2015-02-16")]
        path, opened = self.run_local(sources)
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(4, len(rows))
        self.assertEqual("2015-02-15T00:00:00Z", rows[0]["event_time"])
        self.assertEqual("2015-02-16T00:00:00Z", rows[2]["event_time"])
        self.assertEqual(39, len(rows[0]["features"]))
        self.assertEqual(1, rows[0]["features"]["I1"])
        self.assertEqual("cat26", rows[0]["features"]["C26"])
        self.assertTrue(all(value is None for value in rows[1]["features"].values()))
        self.assertNotIn("label", rows[0]["features"])
        self.assertEqual(4, len({row["event_id"] for row in rows}))
        self.assertEqual(2, opened.call_count)
        provenance = json.loads(path.with_name("provenance.json").read_text())
        self.assertEqual("day", provenance["time_resolution"])
        self.assertEqual("cc-by-nc-sa-4.0", provenance["license"])
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(), provenance["canonical_sha256"]
        )
        original = path.read_bytes()
        repeated, reused = self.run_local(sources)
        self.assertEqual(0, reused.call_count)
        self.assertEqual(original, repeated.read_bytes())

    def test_corrupt_cache_is_not_trusted(self):
        source = self.shard()
        path, _ = self.run_local([source])
        raw = next((path.parent / "raw").glob("*.parquet"))
        raw.write_bytes(raw.read_bytes()[:-1] + b"X")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_local([source])

    def test_download_length_and_digest_fail_before_output_replace(self):
        for corruption in ("length", "hash"):
            with self.subTest(corruption=corruption):
                item, source = self.shard()
                if corruption == "length":
                    item = Shard(item.day, item.path, item.size + 1, item.sha256)
                else:
                    item = Shard(item.day, item.path, item.size, "0" * 64)
                target = self.root / corruption / "records.jsonl"
                with self.assertRaisesRegex(ValueError, "integrity"):
                    self.run_local([(item, source)], output_name=corruption)
                self.assertFalse(target.exists())

    def test_invalid_limit_rejected_before_network(self):
        with patch("ctr_platform.acquire.urlopen") as opened:
            for limit in (True, 0, -1, 1.5, "2", None):
                with self.subTest(limit=limit), self.assertRaises((ValueError, TypeError)):
                    acquire_criteo(self.root / "invalid", limit)
            opened.assert_not_called()

    def test_bad_label_or_schema_and_insufficient_rows(self):
        cases = [dict(label=2), dict(omit="integer_feature_1"), dict(), dict(numeric=float("inf"))]
        for index, kwargs in enumerate(cases):
            with self.subTest(case=kwargs):
                item = self.shard(f"2015-02-{15 + index:02d}", **kwargs)
                with self.assertRaises(ValueError):
                    self.run_local([item], rows=4 if index == 2 else 2)

    def test_identity_stable_across_sample_limits(self):
        item = self.shard()
        path, _ = self.run_local([item], rows=1)
        first = json.loads(path.read_text())["event_id"]
        path, _ = self.run_local([item], rows=2, output_name="larger")
        self.assertEqual(first, json.loads(path.read_text().splitlines()[0])["event_id"])

    def test_completed_generation_refuses_changed_config(self):
        item = self.shard()
        path, _ = self.run_local([item])
        original = path.read_bytes()
        with self.assertRaisesRegex(FileExistsError, "configuration"):
            self.run_local([item], rows=3)
        self.assertEqual(original, path.read_bytes())
        with patch("ctr_platform.acquire.REVISION", "different"):
            with self.assertRaisesRegex(FileExistsError, "configuration"):
                self.run_local([item])

    def test_incomplete_generation_is_not_overwritten(self):
        for only_file in ("records.jsonl", "provenance.json"):
            directory = self.root / only_file
            directory.mkdir()
            target = directory / only_file
            target.write_text("existing")
            with patch("ctr_platform.acquire.urlopen") as opened:
                with self.assertRaisesRegex(ValueError, "Incomplete"):
                    acquire_criteo(directory)
                opened.assert_not_called()
            self.assertEqual("existing", target.read_text())

    def test_tampered_canonical_or_missing_cache_is_rejected_on_reuse(self):
        item = self.shard()
        path, _ = self.run_local([item])
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_local([item])
        path.write_bytes(original)
        next((path.parent / "raw").glob("*.parquet")).unlink()
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_local([item])


if __name__ == "__main__":
    unittest.main()
