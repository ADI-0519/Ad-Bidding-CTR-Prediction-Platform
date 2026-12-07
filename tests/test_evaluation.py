"""Frozen temporal-evaluation acceptance uses only tiny synthetic source shards."""

import math
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ctr_platform.data import Record, parse_timestamp
from ctr_platform.evaluation import evaluate_temporal, render_evaluation


class EvaluationTests(unittest.TestCase):
    def fixture(self, copies=1):
        records, raw, calibrated = [], [], []
        for shard_index, error in enumerate((0.1, 0.2, 0.3, 0.4, 0.45, 0.49)):
            day = f"2024-01-0{shard_index // 2 + 1}"
            for index in range(2 * copies):
                label = index % 2
                records.append(
                    Record(
                        f"criteo/{day}/shard-{shard_index}.parquet/{index}",
                        parse_timestamp(f"{day}T00:00:00Z"),
                        label,
                        {"site": "synthetic"},
                    )
                )
                raw.append(1 - error if label else error)
                calibrated.append(1 - error / 2 if label else error / 2)
        return records, {
            "logistic_regression": np.full(len(records), 0.5),
            "xgboost_raw": np.asarray(raw),
            "xgboost": np.asarray(calibrated),
        }

    def test_known_losses_support_and_positive_means_candidate_worse(self):
        records, predictions = self.fixture()
        report = evaluate_temporal(records, predictions)
        self.assertEqual(report["support"]["count"], 12)
        self.assertEqual(report["support"]["positive_count"], 6)
        self.assertEqual(report["support"]["shard_count"], 6)
        self.assertEqual(len(report["by_day"]), 3)
        self.assertEqual(len(report["by_shard"]), 6)
        first = "criteo/2024-01-01/shard-0.parquet"
        expected = -math.log(0.9) - math.log(2)
        self.assertAlmostEqual(
            report["comparisons"]["xgboost_raw"]["by_shard"][first]["mean_log_loss_difference"],
            expected,
        )
        self.assertLess(report["calibration_comparison"]["pooled"]["mean_log_loss_difference"], 0)
        self.assertEqual(report["by_day"]["2024-01-01"]["support"]["count"], 4)
        predictions["worse"] = np.full(len(records), 0.1)
        worse = evaluate_temporal(records, predictions)["comparisons"]["worse"]["pooled"]
        self.assertGreater(worse["mean_log_loss_difference"], 0)

    def test_bootstrap_is_fixed_paired_shard_resampling_not_iid_row_resampling(self):
        records, predictions = self.fixture()
        first = evaluate_temporal(records, predictions)
        self.assertEqual(first, evaluate_temporal(records, predictions))
        repeated_records, repeated_predictions = self.fixture(copies=10)
        repeated = evaluate_temporal(repeated_records, repeated_predictions)
        a = first["comparisons"]["xgboost_raw"]["pooled"]
        b = repeated["comparisons"]["xgboost_raw"]["pooled"]
        np.testing.assert_allclose(a["ci95"], b["ci95"], atol=1e-12, rtol=0)
        self.assertEqual(a["cluster_count"], 6)
        self.assertEqual(first["uncertainty_protocol"]["resamples"], 2000)
        self.assertEqual(first["uncertainty_protocol"]["seed"], 20261206)
        self.assertIn("conditional", first["uncertainty_protocol"]["scope"])

    def test_unequal_shard_sizes_keep_row_weighted_paired_difference(self):
        records, predictions = self.fixture()
        indices = [0, 1, 2, 3, 2, 3, 2, 3]
        selected = []
        for position, index in enumerate(indices):
            old = records[index]
            prefix = old.event_id.rsplit("/", 1)[0]
            selected.append(Record(f"{prefix}/{position}", old.event_time, old.label, old.features))
        selected_predictions = {name: values[indices] for name, values in predictions.items()}
        result = evaluate_temporal(selected, selected_predictions)
        expected = (2 * -math.log(0.9) + 6 * -math.log(0.8)) / 8 - math.log(2)
        self.assertAlmostEqual(
            result["comparisons"]["xgboost_raw"]["pooled"]["mean_log_loss_difference"], expected
        )

    def test_one_shard_and_one_class_support_are_explicit(self):
        records, predictions = self.fixture()
        report = evaluate_temporal(
            records[:2], {name: values[:2] for name, values in predictions.items()}
        )
        self.assertIsNone(report["comparisons"]["xgboost_raw"]["pooled"]["ci95"])
        zero_records = [
            Record(row.event_id, row.event_time, 0, row.features) for row in records[:2]
        ]
        report = evaluate_temporal(
            zero_records, {name: values[:2] for name, values in predictions.items()}
        )
        self.assertEqual(report["support"]["positive_count"], 0)
        self.assertIsNone(report["pooled"]["logistic_regression"]["roc_auc"])
        self.assertIsNone(report["pooled"]["logistic_regression"]["average_precision"])
        self.assertEqual(
            sum(
                item["count"]
                for item in report["pooled"]["logistic_regression"]["calibration_bins"]
            ),
            2,
        )

    def test_prediction_alignment_and_values_fail_closed(self):
        records, predictions = self.fixture()
        for invalid in (
            np.zeros((12, 1)),
            np.zeros(11),
            np.full(12, np.nan),
            np.full(12, 1.1),
            np.ones(12, dtype=bool),
        ):
            with self.subTest(shape=invalid.shape), self.assertRaises(ValueError):
                evaluate_temporal(records, predictions | {"bad": invalid})
        with self.assertRaises(ValueError):
            evaluate_temporal(records, {"xgboost": predictions["xgboost"]})
        with self.assertRaises(ValueError):
            evaluate_temporal([], predictions)

    def test_source_identity_duplicates_day_mismatch_and_order_are_rejected(self):
        records, predictions = self.fixture()
        invalid_first = [
            Record("unidentified-source", records[0].event_time, 0, records[0].features),
            Record(
                "criteo/2024-01-02/shard.parquet/0", records[0].event_time, 0, records[0].features
            ),
            Record(
                "criteo/2024-01-01/shard.parquet/00", records[0].event_time, 0, records[0].features
            ),
        ]
        for record in invalid_first:
            with self.subTest(event_id=record.event_id), self.assertRaises(ValueError):
                evaluate_temporal([record, *records[1:]], predictions)
        with self.assertRaises(ValueError):
            evaluate_temporal([records[0], records[0], *records[2:]], predictions)
        with self.assertRaises(ValueError):
            evaluate_temporal(
                list(reversed(records)),
                {name: values[::-1] for name, values in predictions.items()},
            )

    @unittest.skipUnless(find_spec("matplotlib"), "research Matplotlib dependency is unavailable")
    def test_rendering_is_explicit_complete_and_refuses_existing_directory(self):
        records, predictions = self.fixture()
        report = evaluate_temporal(records, predictions)
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / "figures"
            self.assertFalse(output.exists())
            paths = render_evaluation(report, output)
            self.assertEqual({path.suffix for path in paths}, {".svg", ".png"})
            self.assertEqual(len(paths), 4)
            self.assertTrue(all(path.is_file() and path.stat().st_size > 0 for path in paths))
            with self.assertRaises(FileExistsError):
                render_evaluation(report, output)


if __name__ == "__main__":
    unittest.main()
