"""Acceptance cases for canonical data audit; fixtures are synthetic."""

import json
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ctr_platform.data import (
    Record,
    SplitPlan,
    load_dataset,
    parse_timestamp,
    validate_development_splits,
    validate_feature_names,
    validate_splits,
)


class DataTests(unittest.TestCase):
    def test_development_validation_needs_no_test_period_and_preserves_overlap_guards(self):
        from tests.support import fixture_splits

        development = {name: rows for name, rows in fixture_splits().items() if name != "test"}
        validate_development_splits(development)
        with self.assertRaises(ValueError):
            validate_development_splits(fixture_splits())
        development["calibrate"] = development["tune"]
        with self.assertRaises(ValueError):
            validate_development_splits(development)

    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "events.jsonl"
        self.plan = SplitPlan(
            fit_start="2024-01-01T00:00:00Z",
            tune_start="2024-01-02T00:00:00Z",
            calibrate_start="2024-01-03T00:00:00Z",
            test_start="2024-01-04T00:00:00Z",
            test_end="2024-01-05T00:00:00Z",
        )
        self.rows = [
            {
                "event_id": f"event-{day}",
                "event_time": f"2024-01-0{day}T00:00:00Z",
                "label": day % 2,
                "features": {"site": "caf\u00e9", "floor": day, "missing": None},
            }
            for day in range(1, 5)
        ]

    def write(self, rows=None) -> bytes:
        if rows is None:
            rows = self.rows
        raw = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")
        self.path.write_bytes(raw)
        return raw

    def assert_invalid_row(self, name: str, value) -> None:
        rows = deepcopy(self.rows)
        rows[0][name] = value
        self.write(rows)
        with self.assertRaisesRegex(ValueError, "line 1"):
            load_dataset(self.path, self.plan)

    def test_timestamp_is_explicit_utc_and_preserves_microseconds(self) -> None:
        parsed = parse_timestamp("2024-02-29T23:59:59.123456Z")
        self.assertEqual(parsed.microsecond, 123456)
        self.assertEqual(parsed.tzinfo, UTC)

    def test_timestamp_rejects_ambiguous_precision_and_invalid_dates(self) -> None:
        for invalid in (
            "2024-01-01",
            "2024-01-01T00:00:00",
            "2024-01-01T00:00:00+00:00",
            "2024-01-01 00:00:00Z",
            "2024-01-01T00:00:00.1234567Z",
            "2024-02-30T00:00:00Z",
            "2024-01-01T24:00:00Z",
            None,
            123,
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_timestamp(invalid)

    def test_split_boundaries_are_strictly_ordered(self) -> None:
        for boundaries in (
            ("2024-01-01T00:00:00Z",) * 5,
            tuple(reversed(tuple(self.plan.boundaries.values()))),
        ):
            with self.subTest(boundaries=boundaries), self.assertRaises(ValueError):
                SplitPlan(*boundaries)

    def test_exact_boundary_assignment_and_manifest(self) -> None:
        raw = self.write()
        dataset = load_dataset(self.path, self.plan)
        self.assertEqual(list(dataset.splits), ["fit", "tune", "calibrate", "test"])
        self.assertEqual(dataset.manifest["input_sha256"], sha256(raw).hexdigest())
        self.assertEqual(dataset.manifest["byte_count"], len(raw))
        self.assertEqual(dataset.manifest["record_count"], 4)
        self.assertEqual(dataset.manifest["split_boundaries"], self.plan.boundaries)
        for day, name in enumerate(dataset.splits, 1):
            row = dataset.splits[name][0]
            self.assertEqual(row.event_id, f"event-{day}")
            self.assertEqual(row.event_time, parse_timestamp(f"2024-01-0{day}T00:00:00Z"))
            self.assertEqual(row.label, day % 2)
            self.assertEqual(
                row.features, {"site": "caf\u00e9", "floor": float(day), "missing": None}
            )
            self.assertIsInstance(row.features["floor"], float)
            self.assertNotIn("label", row.features)
            self.assertEqual(
                dataset.manifest["splits"][name],
                {
                    "count": 1,
                    "positive_count": day % 2,
                    "min_event_time": f"2024-01-0{day}T00:00:00Z",
                    "max_event_time": f"2024-01-0{day}T00:00:00Z",
                },
            )
        json.dumps(dataset.manifest, allow_nan=False)
        self.assertNotIn("caf\u00e9", json.dumps(dataset.manifest, ensure_ascii=False))

    def test_deterministic_and_hash_sensitive_to_line_endings(self) -> None:
        raw = self.write()
        first = load_dataset(self.path, self.plan)
        self.assertEqual(first, load_dataset(self.path, self.plan))
        self.path.write_bytes(raw.replace(b"\n", b"\r\n"))
        second = load_dataset(self.path, self.plan)
        self.assertEqual(first.splits, second.splits)
        self.assertNotEqual(first.manifest["input_sha256"], second.manifest["input_sha256"])

    def test_pre_boundary_rows_stay_in_previous_split_and_equal_times_allowed(self) -> None:
        rows = deepcopy(self.rows)
        extra = deepcopy(rows[0])
        extra.update(event_id="same-time")
        before = deepcopy(rows[0])
        before.update(event_id="before-tune", event_time="2024-01-01T23:59:59.999999Z", label=0)
        self.write([rows[0], extra, before, *rows[1:]])
        dataset = load_dataset(self.path, self.plan)
        self.assertEqual(len(dataset.splits["fit"]), 3)
        self.assertEqual(dataset.manifest["splits"]["fit"]["positive_count"], 2)
        self.assertEqual(dataset.manifest["splits"]["fit"]["max_event_time"], before["event_time"])

    def test_duplicate_event_ids_fail_globally(self) -> None:
        rows = deepcopy(self.rows)
        rows[3]["event_id"] = rows[0]["event_id"]
        self.write(rows)
        with self.assertRaisesRegex(ValueError, "line 4.*duplicate"):
            load_dataset(self.path, self.plan)

    def test_labels_are_binary_integers_not_bools_or_floats(self) -> None:
        for invalid in (-1, 2, True, False, 0.0, 1.0, "1", None):
            with self.subTest(invalid=invalid):
                self.assert_invalid_row("label", invalid)

    def test_event_ids_are_nonblank_strings(self) -> None:
        for invalid in ("", "  ", None, 12):
            with self.subTest(invalid=invalid):
                self.assert_invalid_row("event_id", invalid)

    def test_feature_schema_and_direct_leakage_are_rejected(self) -> None:
        for invalid in (
            {},
            [],
            None,
            {"": "x"},
            {"  ": 1},
            {"a": True},
            {"a": [1]},
            {"a": {}},
            {"a": float("inf")},
            {"a": float("nan")},
            {"a": 10**400},
        ):
            with self.subTest(invalid=invalid):
                self.assert_invalid_row("features", invalid)
        for name in ("label", "CLICK", "target", "payprice", "bidprice", "logtype", " conversion "):
            with self.subTest(name=name):
                self.assert_invalid_row("features", {name: 1})

    def test_missing_extra_fields_and_nonobject_records_fail(self) -> None:
        for field in self.rows[0]:
            rows = deepcopy(self.rows)
            del rows[0][field]
            self.write(rows)
            with self.subTest(missing=field), self.assertRaisesRegex(ValueError, "line 1"):
                load_dataset(self.path, self.plan)
        rows = deepcopy(self.rows)
        rows[0]["extra"] = 123
        self.write(rows)
        with self.assertRaisesRegex(ValueError, "line 1"):
            load_dataset(self.path, self.plan)
        self.path.write_text("[]\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "line 1"):
            load_dataset(self.path, self.plan)

    def test_duplicate_json_keys_blank_lines_and_invalid_encoding_fail(self) -> None:
        for raw in (
            b'{"event_id":"a","event_id":"b"}\n',
            b'{"features":{"site":"a","site":"b"}}\n',
            b"\n",
            b"{broken}\n",
            b"\xff\n",
        ):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, "line 1"):
                    load_dataset(self.path, self.plan)

    def test_unsorted_and_outside_range_rows_fail(self) -> None:
        self.write(list(reversed(self.rows)))
        with self.assertRaisesRegex(ValueError, "line 2.*chronolog"):
            load_dataset(self.path, self.plan)
        for timestamp in ("2023-12-31T23:59:59Z", "2024-01-05T00:00:00Z"):
            with self.subTest(timestamp=timestamp):
                self.assert_invalid_row("event_time", timestamp)

    def test_empty_file_or_empty_split_fails_but_single_class_splits_are_valid(self) -> None:
        self.path.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "empty"):
            load_dataset(self.path, self.plan)
        self.write(self.rows[:3])
        with self.assertRaisesRegex(ValueError, "test.*empty|empty.*test"):
            load_dataset(self.path, self.plan)
        rows = deepcopy(self.rows)
        for row in rows:
            row["label"] = 0
        self.write(rows)
        self.assertEqual(
            sum(
                part["positive_count"]
                for part in load_dataset(self.path, self.plan).manifest["splits"].values()
            ),
            0,
        )

    def test_direct_records_cannot_bypass_source_invariants(self) -> None:
        values = {
            "event_id": "direct",
            "event_time": parse_timestamp("2024-01-01T00:00:00Z"),
            "label": 1,
            "features": {"site": "news", "floor": 1},
        }
        for field, invalid in (
            ("event_id", " "),
            ("label", True),
            ("label", 1.0),
            ("event_time", datetime(2024, 1, 1)),
            ("event_time", datetime(2024, 1, 1, tzinfo=timezone(timedelta(hours=1)))),
            ("event_time", "2024-01-01T00:00:00Z"),
            ("features", {"CLICK": 1}),
            ("features", {"site": True}),
        ):
            with self.subTest(field=field, invalid=invalid), self.assertRaises(ValueError):
                Record(**(values | {field: invalid}))
        record = Record(**values)
        self.assertIsInstance(record.features["floor"], float)
        values["features"]["site"] = "changed caller input"
        self.assertEqual(record.features["site"], "news")

    def test_feature_name_validation_can_be_shared_by_serving_encoder(self) -> None:
        validate_feature_names(["site", "floor"])
        for names in ([], [""], ["  "], [12], ["LABEL"], [" click "]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                validate_feature_names(names)

    def test_public_split_validation_accepts_loader_output_and_single_class(self) -> None:
        self.write()
        splits = load_dataset(self.path, self.plan).splits
        self.assertIsNone(validate_splits(splits))
        single_class = {
            name: [Record(row.event_id, row.event_time, 0, row.features) for row in records]
            for name, records in splits.items()
        }
        self.assertIsNone(validate_splits(single_class))

    def test_public_split_validation_rejects_overlap_duplicate_and_unsorted_records(self) -> None:
        self.write()
        splits = load_dataset(self.path, self.plan).splits
        for replacement in (
            Record("duplicate", splits["fit"][0].event_time, 0, {"site": "x"}),
            Record("earlier", parse_timestamp("2023-12-31T00:00:00Z"), 0, {"site": "x"}),
        ):
            changed = dict(splits)
            changed["tune"] = [replacement]
            with (
                self.subTest(replacement=replacement),
                self.assertRaisesRegex(ValueError, "chronolog|overlap"),
            ):
                validate_splits(changed)
        changed = dict(splits)
        source = splits["test"][0]
        changed["test"] = [
            Record(splits["fit"][0].event_id, source.event_time, source.label, source.features)
        ]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            validate_splits(changed)
        changed = dict(splits)
        changed["fit"] = [
            Record("later", parse_timestamp("2024-01-01T12:00:00Z"), 0, {"site": "x"}),
            *splits["fit"],
        ]
        with self.assertRaisesRegex(ValueError, "chronolog"):
            validate_splits(changed)

    def test_public_split_validation_rejects_missing_empty_and_nonrecords(self) -> None:
        self.write()
        splits = load_dataset(self.path, self.plan).splits
        missing = dict(splits)
        del missing["test"]
        for changed in (
            missing,
            splits | {"other": []},
            splits | {"fit": []},
            splits | {"fit": [object()]},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                validate_splits(changed)


if __name__ == "__main__":
    unittest.main()
