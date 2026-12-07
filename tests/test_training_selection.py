"""Development-only model selection and budget contracts; synthetic data only."""

import unittest
import warnings
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

from ctr_platform.model import load_bundle
from ctr_platform.training import (
    TrainingConfig,
    binary_log_losses,
    evaluate,
    export_bundle,
    fit_development,
    validate_predictions,
)
from tests.support import fixture_splits


class DevelopmentSelectionTests(unittest.TestCase):
    def setUp(self):
        self.splits = fixture_splits(40)
        self.config = TrainingConfig(n_features=128, max_rounds=8, early_stopping_rounds=2)
        self.grid = [
            {"max_depth": 2, "min_child_weight": 5, "eta": 0.1},
            {"max_depth": 3, "min_child_weight": 5, "eta": 0.1},
        ]

    def fit(self, **kwargs):
        options = {"lr_cs": (0.1,), "xgboost_grid": self.grid}
        options.update(kwargs)
        return fit_development(
            self.splits["fit"],
            self.splits["tune"],
            self.splits["calibrate"],
            self.config,
            **options,
        )

    def test_development_callbacks_precede_calibration_and_export_uses_shared_prediction(self):
        events = []
        self.splits["calibrate"] = [
            replace(record, label=int(index < 30))
            for index, record in enumerate(self.splits["calibrate"])
        ]
        original_fit = LogisticRegression.fit

        def observe_fit(estimator, matrix, labels, **kwargs):
            if estimator.solver == "lbfgs":
                self.assertEqual(3, len(events))
                np.testing.assert_array_equal(
                    labels, [record.label for record in self.splits["calibrate"]]
                )
            return original_fit(estimator, matrix, labels, **kwargs)

        with patch("ctr_platform.training.LogisticRegression.fit", new=observe_fit):
            fitted = self.fit(progress_callback=events.append)
        self.assertEqual(
            ["logistic_regression", "xgboost", "xgboost"], [event["family"] for event in events]
        )
        self.assertEqual(3, len({event["trial_id"] for event in events}))
        self.assertTrue(all(event["status"] == "completed" for event in events))
        self.assertTrue(all(event["elapsed_cpu_seconds"] >= 0 for event in events))
        self.assertNotIn("test_metrics", fitted.report)
        self.assertEqual(0.5, fitted.fit_prevalence)
        rows = [record.features for record in self.splits["test"][:4]]
        with TemporaryDirectory() as temp:
            destination = Path(temp) / "bundle"
            export_bundle(fitted, destination, fitted.report)
            restored = load_bundle(destination)
            for predictor in ("xgboost", "xgboost_raw", "logistic_regression"):
                np.testing.assert_allclose(
                    restored.predict(rows, predictor=predictor),
                    fitted.to_bundle().predict(rows, predictor=predictor),
                    atol=1e-7,
                    rtol=0,
                )
            with self.assertRaises(FileExistsError):
                export_bundle(fitted, destination, fitted.report)

    def test_calibration_label_changes_cannot_change_selection_or_raw_booster(self):
        first = self.fit()
        self.splits["calibrate"] = [
            replace(record, label=int(index < 30))
            for index, record in enumerate(self.splits["calibrate"])
        ]
        second = self.fit()
        self.assertEqual(first.report["selected_lr_C"], second.report["selected_lr_C"])
        self.assertEqual(
            first.report["selected_xgboost_parameters"],
            second.report["selected_xgboost_parameters"],
        )
        rows = [record.features for record in self.splits["tune"]]
        np.testing.assert_array_equal(
            first.to_bundle().predict(rows, predictor="xgboost_raw"),
            second.to_bundle().predict(rows, predictor="xgboost_raw"),
        )
        self.assertNotEqual((first.slope, first.intercept), (second.slope, second.intercept))

    def test_exact_development_ties_keep_the_predeclared_candidate_order(self):
        for name in ("fit", "tune", "calibrate"):
            self.splits[name] = [
                replace(record, features={"count": 0.0}) for record in self.splits[name]
            ]
        fitted = self.fit(lr_cs=(10.0, 0.1), xgboost_grid=[self.grid[1], self.grid[0]])
        self.assertEqual(10.0, fitted.report["selected_lr_C"])
        self.assertEqual(3, fitted.report["selected_xgboost_parameters"]["max_depth"])
        self.assertEqual(
            fitted.report["xgboost_tune_candidates"][0]["tune_log_loss"],
            fitted.report["xgboost_tune_candidates"][1]["tune_log_loss"],
        )

    def test_chronology_empty_roles_and_future_schema_fields_fail_before_fitting(self):
        with patch("ctr_platform.training.LogisticRegression") as linear:
            for bad in ([], self.splits["fit"], self.splits["test"]):
                with self.subTest(bad_count=len(bad)), self.assertRaises(ValueError):
                    fit_development(self.splits["fit"], bad, self.splits["calibrate"], self.config)
            linear.assert_not_called()
        self.splits["tune"][0] = replace(
            self.splits["tune"][0], features={"site": "new", "count": 1, "future_only": 1}
        )
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.fit()

    def test_budget_exhaustion_inside_xgboost_aborts_and_records_failed_trial(self):
        clock = [0.0]
        events = []

        def guarded_native(_params, _matrix, **kwargs):
            clock[0] = 2.0
            self.assertTrue(kwargs["callbacks"])
            for callback in kwargs["callbacks"]:
                callback.before_iteration(None, 0, {})
            self.fail("native training continued after CPU budget exhaustion")

        with (
            patch("ctr_platform.training.time.process_time", side_effect=lambda: clock[0]),
            patch("ctr_platform.training.xgb.train", side_effect=guarded_native),
        ):
            with self.assertRaisesRegex(TimeoutError, "CPU"):
                self.fit(cpu_budget_seconds=1, progress_callback=events.append)
        self.assertEqual("failed", events[-1]["status"])
        self.assertEqual("xgboost", events[-1]["family"])
        self.assertEqual("TimeoutError", events[-1]["error_type"])

    def test_convergence_warnings_and_callback_failures_are_not_suppressed(self):
        events = []

        def nonconverged(*_args, **_kwargs):
            warnings.warn("controlled nonconvergence", ConvergenceWarning, stacklevel=2)

        with patch("ctr_platform.training.LogisticRegression.fit", side_effect=nonconverged):
            with self.assertRaises(ConvergenceWarning):
                self.fit(progress_callback=events.append)
        self.assertEqual("failed", events[-1]["status"])
        self.assertEqual("ConvergenceWarning", events[-1]["error_type"])

        def broken_callback(_event):
            raise OSError("trial artifact unavailable")

        with self.assertRaisesRegex(OSError, "trial artifact"):
            self.fit(progress_callback=broken_callback)

    def test_invalid_budget_grid_and_regularisation_do_not_start_native_training(self):
        cases = (
            {"cpu_budget_seconds": True},
            {"cpu_budget_seconds": float("nan")},
            {"cpu_budget_seconds": 0},
            {"lr_cs": (True,)},
            {"lr_cs": ()},
            {"xgboost_grid": []},
            {"xgboost_grid": [{"seed": 2}]},
            {"xgboost_grid": [{"max_depth": True}]},
        )
        with patch("ctr_platform.training.xgb.train") as native:
            for options in cases:
                with self.subTest(options=options), self.assertRaises(ValueError):
                    self.fit(**options)
            native.assert_not_called()


class SharedEvaluationTests(unittest.TestCase):
    def test_per_row_losses_and_one_class_slices_have_explicit_support(self):
        labels, probabilities = np.array([0, 1, 1, 0]), np.array([0.0, 1.0, 0.25, 0.75])
        losses = binary_log_losses(labels, probabilities)
        self.assertAlmostEqual(float(losses.mean()), log_loss(labels, probabilities, labels=[0, 1]))
        self.assertEqual(float(losses.mean()), evaluate(labels, probabilities)["log_loss"])
        report = evaluate(np.array([0, 0]), np.array([0.1, 0.2]))
        self.assertIsNone(report["roc_auc"])
        self.assertIsNone(report["average_precision"])
        self.assertEqual(2, report["count"])
        self.assertEqual(0, report["positive_count"])
        self.assertEqual(2, sum(row["count"] for row in report["calibration_bins"]))

    def test_invalid_label_probability_pairs_are_rejected_without_coercing_bools(self):
        cases = (
            ([False, 1], [0.1, 0.2]),
            ([0.0, 1.0], [0.1, 0.2]),
            ([0, 2], [0.1, 0.2]),
            ([0, 1], [0.2]),
            ([0, 1], [True, 0.2]),
            ([0, 1], [float("nan"), 0.2]),
            ([0, 1], [-0.1, 0.2]),
            ([], []),
            ([[0, 1]], [[0.1, 0.2]]),
        )
        for labels, probabilities in cases:
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                validate_predictions(labels, probabilities)


if __name__ == "__main__":
    unittest.main()
