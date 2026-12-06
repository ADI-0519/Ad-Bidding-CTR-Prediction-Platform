"""Local-only manifest acquisition tests; no real future labels or network."""

import copy
import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from ctr_platform.acquire import REVISION, SOURCE
from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.sampling import sample_manifest


class ManifestSamplingTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sources = {}
        self.manifest = {
            "protocol_version": 1,
            "source": SOURCE,
            "revision": REVISION,
            "seed": 7,
            "selected_source_bytes": 0,
            "intended_rows": 0,
            "selection": [],
        }
        for day_index, day in enumerate(("2015-02-15", "2015-02-16")):
            shards = []
            for shard_index in range(2):
                number = day_index * 2 + shard_index
                path = f"data/day={day}/part-{number:05d}-99c339d5-fbac-4110-9dcf-75453a61a5c1.c000.snappy.parquet"
                file = self.root / f"source-{number}.parquet"
                values = {"label": [index % 2 for index in range(12)]}
                values.update(
                    {
                        f"integer_feature_{n}": list(range(12)) if n == 1 else [None] * 12
                        for n in range(1, 14)
                    }
                )
                values.update(
                    {
                        f"categorical_feature_{n}": [f"row-{index}" for index in range(12)]
                        for n in range(1, 27)
                    }
                )
                pq.write_table(pa.table(values), file)
                sha = file_sha256(file)
                shards.append(
                    {
                        "path": path,
                        "bytes": file.stat().st_size,
                        "sha256": sha,
                        "rows_to_select": 3,
                        "row_seed_sha256": "abcd"[number] * 64,
                    }
                )
                self.sources[f"{SOURCE}/resolve/{REVISION}/{path}"] = file
                self.manifest["selected_source_bytes"] += file.stat().st_size
                self.manifest["intended_rows"] += 3
            self.manifest["selection"].append(
                {
                    "day": day,
                    "candidate_shards": 2,
                    "listing_sha256": "a" * 64,
                    "listing_url": f"https://huggingface.co/api/datasets/criteo/CriteoClickLogs/tree/{REVISION}/data/day={day}?limit=1000",
                    "shards": shards,
                }
            )
        self.manifest_path = self.root / "protocol.json"
        self.save()

    def save(self):
        self.manifest_path.write_bytes(canonical_json(self.manifest))

    def run_local(self, output="sample", **kwargs):
        def local_open(url, **_):
            return self.sources[url].open("rb")

        with patch("ctr_platform.acquire.urlopen", side_effect=local_open) as opened:
            path = sample_manifest(self.manifest_path, self.root / output, **kwargs)
        return path, opened

    def test_exact_seeded_nonprefix_selection_original_ids_schema_and_reuse(self):
        # Force real Arrow batches across selection boundaries without creating
        # a large fixture or replacing the actual Parquet reader/conversion.
        parquet_file = pq.ParquetFile

        class SmallBatches:
            def __init__(self, path):
                self.reader = parquet_file(path)

            def __getattr__(self, name):
                return getattr(self.reader, name)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.reader.close()

            def iter_batches(self, **kwargs):
                return self.reader.iter_batches(**{**kwargs, "batch_size": 4})

        with patch("ctr_platform.sampling.pq.ParquetFile", SmallBatches):
            path, opened = self.run_local(max_source_bytes=self.manifest["selected_source_bytes"])
        self.assertEqual(4, opened.call_count)
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        expected = []
        for day in self.manifest["selection"]:
            for shard in day["shards"]:
                indices = sorted(
                    random.Random(int(shard["row_seed_sha256"], 16)).sample(range(12), 3)
                )
                self.assertNotEqual([0, 1, 2], indices)
                expected.extend((day["day"], Path(shard["path"]).name, index) for index in indices)
        self.assertEqual(12, len(rows))
        self.assertEqual(12, len({row["event_id"] for row in rows}))
        for row, (day, shard, index) in zip(rows, expected, strict=True):
            self.assertEqual(f"criteo/{day}/{shard}/{index}", row["event_id"])
            self.assertEqual(f"{day}T00:00:00Z", row["event_time"])
            self.assertEqual(index, row["features"]["I1"])
            self.assertIsNone(row["features"]["I2"])
            self.assertEqual(f"row-{index}", row["features"]["C26"])
            self.assertEqual(39, len(row["features"]))
            self.assertNotIn("label", row["features"])
        provenance = json.loads(path.with_name("provenance.json").read_text())
        self.assertEqual(file_sha256(self.manifest_path), provenance["manifest_sha256"])
        self.assertEqual(file_sha256(path), provenance["canonical_sha256"])
        self.assertTrue(
            all(len(shard["selected_indices_sha256"]) == 64 for shard in provenance["shards"])
        )
        old = path.read_bytes()
        again, reused = self.run_local()
        self.assertEqual(0, reused.call_count)
        self.assertEqual(old, again.read_bytes())

    def test_manifest_budget_pin_path_seed_and_total_errors_fail_before_source_access(self):
        original = copy.deepcopy(self.manifest)
        for name in ("bytes", "rows", "source", "revision", "path", "day", "seed", "bool_size"):
            with self.subTest(name=name):
                self.manifest = copy.deepcopy(original)
                shard = self.manifest["selection"][0]["shards"][0]
                if name == "bytes":
                    self.manifest["selected_source_bytes"] += 1
                elif name == "rows":
                    self.manifest["intended_rows"] += 1
                elif name == "source":
                    self.manifest["source"] = "https://example.invalid"
                elif name == "revision":
                    self.manifest["revision"] = "f" * 40
                elif name == "path":
                    shard["path"] = "../escape.parquet"
                elif name == "day":
                    self.manifest["selection"][0]["day"] = "2015-02-30"
                elif name == "seed":
                    shard["row_seed_sha256"] = "wrong"
                else:
                    shard["bytes"] = True
                self.save()
                with patch("ctr_platform.acquire.urlopen") as opened, self.assertRaises(ValueError):
                    sample_manifest(self.manifest_path, self.root / name)
                opened.assert_not_called()
        self.manifest = original
        self.save()
        with self.assertRaisesRegex(ValueError, "budget"):
            self.run_local(max_source_bytes=original["selected_source_bytes"] - 1)

    def test_insufficient_rows_or_selected_bad_labels_never_seal_generation(self):
        self.manifest["selection"][0]["shards"][0]["rows_to_select"] = 13
        self.manifest["intended_rows"] += 10
        self.save()
        with self.assertRaisesRegex(ValueError, "rows"):
            self.run_local("too-small")
        self.assertFalse((self.root / "too-small/provenance.json").exists())
        self.manifest["selection"][0]["shards"][0]["rows_to_select"] = 3
        self.manifest["intended_rows"] -= 10
        first = next(iter(self.sources.values()))
        table = pq.read_table(first).set_column(0, "label", pa.array([2] * 12))
        pq.write_table(table, first)
        shard = self.manifest["selection"][0]["shards"][0]
        self.manifest["selected_source_bytes"] += first.stat().st_size - shard["bytes"]
        shard.update(bytes=first.stat().st_size, sha256=file_sha256(first))
        self.save()
        with self.assertRaisesRegex(ValueError, "label"):
            self.run_local("bad-label")
        self.assertFalse((self.root / "bad-label/records.jsonl").exists())

    def test_changed_manifest_corrupt_output_or_raw_cache_is_not_reused(self):
        path, _ = self.run_local()
        original_manifest = self.manifest_path.read_bytes()
        self.manifest["seed"] += 1
        self.save()
        with self.assertRaises(FileExistsError):
            self.run_local()
        self.manifest_path.write_bytes(original_manifest)
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_local()
        path.write_bytes(original)
        seal = path.with_name("provenance.json")
        old_seal = seal.read_bytes()
        changed = json.loads(old_seal)
        changed["shards"][0]["selected_indices_sha256"] = "0" * 64
        seal.write_bytes(canonical_json(changed))
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_local()
        seal.write_bytes(old_seal)
        raw = next((path.parent / "raw").glob("*.parquet"))
        raw.write_bytes(raw.read_bytes()[:-1] + b"X")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_local()

    def test_corrupt_download_and_incomplete_generation_fail_closed(self):
        first = next(iter(self.sources.values()))
        first.write_bytes(b"not the pinned source")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_local("corrupt")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.run_local("corrupt")
        self.assertFalse((self.root / "corrupt/provenance.json").exists())


if __name__ == "__main__":
    unittest.main()
