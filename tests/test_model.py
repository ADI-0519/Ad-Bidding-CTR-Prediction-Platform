"""Model/feature acceptance checks use genuinely trained, deliberately tiny models."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.sparse import csr_matrix

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.features import FeatureEncoder
from ctr_platform.model import load_bundle
from ctr_platform.training import TrainingConfig, train
from tests.support import fixture_splits


class FeatureTests(unittest.TestCase):
    def test_fit_validates_rows_without_building_an_unused_sparse_matrix(self):
        with patch(
            "ctr_platform.features.FeatureHasher.transform",
            side_effect=AssertionError("unused hashing"),
        ):
            encoder = FeatureEncoder.fit([{"count": 1.0}, {"count": None}], n_features=128)
            self.assertEqual(
                encoder.feature_schema
                if hasattr(encoder, "feature_schema")
                else dict(encoder.schema),
                {"count": "numeric"},
            )
            with self.assertRaises(ValueError):
                FeatureEncoder.fit([{"count": float("inf")}], n_features=128)

    def setUp(self) -> None:
        self.rows = [{"site": "news", "count": 0.0}, {"site": "shop", "count": None}]
        self.encoder = FeatureEncoder.fit(self.rows, n_features=128)

    def test_single_and_batch_transform_agree(self) -> None:
        batch = self.encoder.transform(self.rows)
        np.testing.assert_array_equal(
            batch[0].toarray(), self.encoder.transform(self.rows[:1]).toarray()
        )
        self.assertEqual(batch.shape, (2, 128))

    def test_missing_and_zero_are_distinct(self) -> None:
        matrix = self.encoder.transform([{"count": 0.0}, {"count": None}])
        self.assertFalse(np.array_equal(matrix[0].toarray(), matrix[1].toarray()))

    def test_unseen_category_is_supported_but_unknown_field_is_not(self) -> None:
        self.assertEqual(self.encoder.transform([{"site": "new"}]).shape, (1, 128))
        with self.assertRaises(ValueError):
            self.encoder.transform([{"click": 1.0}])

    def test_feature_type_drift_and_nonfinite_values_fail(self) -> None:
        for row in ({"count": "wrong"}, {"site": 1.0}, {"count": True}, {"count": float("nan")}):
            with self.subTest(row=row), self.assertRaises((TypeError, ValueError)):
                self.encoder.transform([row])

    def test_schema_cannot_be_changed_by_constructor_or_export_alias(self) -> None:
        schema = {"site": "categorical"}
        encoder = FeatureEncoder(schema, 128)
        before = encoder.transform([{"site": "news"}]).toarray()
        schema["site"] = "numeric"
        encoder.to_dict()["schema"]["site"] = "numeric"
        with self.assertRaises(TypeError):
            encoder.schema["site"] = "numeric"
        np.testing.assert_array_equal(encoder.transform([{"site": "news"}]).toarray(), before)

    def test_all_null_fit_fields_and_outcome_names_are_rejected(self) -> None:
        for rows in ([{"unknown": None}], [{"label": 0.0}, {"label": 1.0}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                FeatureEncoder.fit(rows)


class BundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory()
        cls.bundle_path = Path(cls.temporary.name) / "bundle"
        cls.splits = fixture_splits()
        cls.report = train(
            cls.splits,
            {"source": "synthetic test fixture, not evaluation evidence"},
            cls.bundle_path,
            TrainingConfig(n_features=128, max_rounds=12, early_stopping_rounds=3),
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def test_real_model_bundle_predicts_ordered_probabilities(self) -> None:
        bundle = load_bundle(self.bundle_path)
        rows = [record.features for record in self.splits["test"][:8]]
        predictions = bundle.predict(rows)
        singletons = np.array([bundle.predict([row])[0] for row in rows])
        np.testing.assert_allclose(predictions, singletons, atol=1e-7, rtol=0)
        self.assertEqual(predictions.shape, (8,))
        self.assertTrue(np.isfinite(predictions).all())
        self.assertTrue(((predictions >= 0) & (predictions <= 1)).all())
        self.assertEqual(len(bundle.bundle_id), 64)

    def test_load_round_trip_and_comparator_paths(self) -> None:
        first, second = load_bundle(self.bundle_path), load_bundle(self.bundle_path)
        rows = [record.features for record in self.splits["test"][:5]]
        for predictor in ("xgboost", "xgboost_raw", "logistic_regression"):
            np.testing.assert_allclose(
                first.predict(rows, predictor=predictor), second.predict(rows, predictor=predictor)
            )
        self.assertEqual(first.bundle_id, second.bundle_id)
        self.assertEqual(
            set(self.report["test_metrics"]),
            {"constant", "logistic_regression", "xgboost_raw", "xgboost"},
        )

    def test_encoded_and_raw_rows_share_all_prediction_paths_without_rehashing(self) -> None:
        from unittest.mock import patch

        bundle = load_bundle(self.bundle_path)
        rows = [record.features for record in self.splits["test"][:4]]
        encoded = bundle.encoder.transform(rows)
        for predictor in ("xgboost", "xgboost_raw", "logistic_regression"):
            expected = bundle.predict(rows, predictor=predictor)
            with (
                patch.object(FeatureEncoder, "transform", side_effect=AssertionError("rehash")),
                patch(
                    "ctr_platform.model.time.perf_counter_ns",
                    side_effect=AssertionError("extra clock"),
                ),
            ):
                actual = bundle.predict_encoded(encoded, predictor=predictor)
            np.testing.assert_array_equal(actual, expected)
        for invalid in (
            csr_matrix((0, 128)),
            csr_matrix((1, 127)),
            np.zeros((1, 128)),
            csr_matrix(([np.inf], ([0], [0])), shape=(1, 128)),
        ):
            with self.subTest(shape=invalid.shape), self.assertRaises(ValueError):
                bundle.predict_encoded(invalid)

    def test_optional_prediction_timing_keeps_outputs_and_executes_model_once(self) -> None:
        from unittest.mock import patch

        bundle = load_bundle(self.bundle_path)
        rows = [record.features for record in self.splits["test"][:3]]
        for predictor in ("xgboost", "xgboost_raw", "logistic_regression"):
            timings = []
            expected = bundle.predict(rows, predictor=predictor)
            with patch.object(
                bundle.booster, "inplace_predict", wraps=bundle.booster.inplace_predict
            ) as native:
                actual = bundle.predict(rows, predictor=predictor, timing_callback=timings.append)
            np.testing.assert_array_equal(actual, expected)
            self.assertEqual(len(timings), 1)
            timing = timings[0]
            self.assertEqual(timing.row_count, 3)
            self.assertLessEqual(timing.transform_start_ns, timing.transform_end_ns)
            self.assertLessEqual(timing.transform_end_ns, timing.model_call_start_ns)
            self.assertLessEqual(timing.model_call_start_ns, timing.model_call_end_ns)
            self.assertLessEqual(timing.model_call_end_ns, timing.postprocess_end_ns)
            self.assertEqual(native.call_count, 0 if predictor == "logistic_regression" else 1)

    def test_prediction_timing_callback_failure_propagates_without_mutating_bundle(self) -> None:
        bundle = load_bundle(self.bundle_path)
        rows = [self.splits["test"][0].features]
        expected = bundle.predict(rows)

        def fail(_timing):
            raise OSError("controlled diagnostic write failure")

        with self.assertRaisesRegex(OSError, "diagnostic write"):
            bundle.predict(rows, timing_callback=fail)
        np.testing.assert_array_equal(bundle.predict(rows), expected)

    def test_model_is_not_refitted_or_mutated_by_prediction(self) -> None:
        bundle = load_bundle(self.bundle_path)
        rows = [self.splits["test"][0].features]
        before = bundle.predict(rows).copy()
        bundle.predict([{"site": "never-seen", "count": None}])
        np.testing.assert_array_equal(bundle.predict(rows), before)

    def test_corrupt_artifact_is_rejected(self) -> None:
        import shutil

        with tempfile.TemporaryDirectory() as temporary:
            copied = Path(temporary) / "bad"
            shutil.copytree(self.bundle_path, copied)
            with (copied / "calibrator.json").open("a", encoding="utf-8") as stream:
                stream.write(" ")
            with self.assertRaisesRegex(ValueError, "checksum"):
                load_bundle(copied)

    def test_manifest_unsupported_version_is_rejected(self) -> None:
        import shutil

        with tempfile.TemporaryDirectory() as temporary:
            copied = Path(temporary) / "bad"
            shutil.copytree(self.bundle_path, copied)
            manifest_path = copied / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["format_version"] = 999
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_bundle(copied)

    def test_checksum_consistent_invalid_numeric_artifacts_fail_before_prediction(self) -> None:
        # Recompute the manifest: checksums detect corruption, not authenticity or
        # semantic validity. A self-consistent but invalid bundle must still fail.
        cases = (
            ("linear_shape", "linear.npz", {"coefficients": np.zeros(127), "intercept": 0.0}),
            ("intercept_shape", "linear.npz", {"coefficients": np.zeros(128), "intercept": [0.0]}),
            ("linear_nan", "linear.npz", {"coefficients": np.full(128, np.nan), "intercept": 0.0}),
            ("intercept_inf", "linear.npz", {"coefficients": np.zeros(128), "intercept": np.inf}),
            ("calibrator_nan", "calibrator.json", {"slope": float("nan"), "intercept": 0.0}),
            ("calibrator_inf", "calibrator.json", {"slope": 1.0, "intercept": float("inf")}),
            ("calibrator_shape", "calibrator.json", {"slope": [1.0], "intercept": [0.0]}),
        )
        for name, filename, content in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temporary:
                copied = Path(temporary) / "bad"
                shutil.copytree(self.bundle_path, copied)
                artifact = copied / filename
                if filename.endswith(".npz"):
                    np.savez_compressed(artifact, **content)
                else:
                    # Intentionally write nonstandard NaN/Infinity: semantic
                    # guards must refuse them even with a matching checksum.
                    artifact.write_text(json.dumps(content), encoding="utf-8")
                manifest_path = copied / "manifest.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["files"][filename] = file_sha256(artifact)
                manifest_path.write_bytes(canonical_json(manifest))
                with self.assertRaisesRegex(ValueError, "invalid (linear|calibration)"):
                    load_bundle(copied)

    def test_checksum_consistent_encoder_contract_and_native_dimension_mismatch_fail(self) -> None:
        for change in ("algorithm", "feature_kind", "dimension"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temporary:
                copied = Path(temporary) / "bad"
                shutil.copytree(self.bundle_path, copied)
                encoder_path = copied / "encoder.json"
                encoder = json.loads(encoder_path.read_text(encoding="utf-8"))
                changed = ["encoder.json"]
                if change == "algorithm":
                    encoder["algorithm"] = "unrecognised-transform"
                elif change == "feature_kind":
                    encoder["schema"]["site"] = "unsupported"
                else:
                    # Keep the linear shape self-consistent to reach the native
                    # tree model dimension guard rather than an earlier check.
                    encoder["n_features"] = 256
                    np.savez_compressed(
                        copied / "linear.npz", coefficients=np.zeros(256), intercept=0.0
                    )
                    changed.append("linear.npz")
                encoder_path.write_bytes(canonical_json(encoder))
                manifest_path = copied / "manifest.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                for filename in changed:
                    manifest["files"][filename] = file_sha256(copied / filename)
                manifest_path.write_bytes(canonical_json(manifest))
                with self.assertRaises(ValueError):
                    load_bundle(copied)

    def test_existing_experiment_cannot_be_overwritten(self) -> None:
        with self.assertRaises(FileExistsError):
            train(self.splits, {}, self.bundle_path, TrainingConfig(max_rounds=3))

    def test_empty_and_single_class_training_splits_fail(self) -> None:
        for name in ("fit", "tune", "calibrate", "test"):
            for records in ([], [record for record in self.splits[name] if record.label == 0]):
                with (
                    self.subTest(name=name, empty=not records),
                    tempfile.TemporaryDirectory() as temporary,
                ):
                    changed = dict(self.splits)
                    changed[name] = records
                    with self.assertRaises(ValueError):
                        train(changed, {}, Path(temporary) / "bundle", TrainingConfig(max_rounds=3))

    def test_public_training_rejects_overlapping_or_reversed_splits(self) -> None:
        for changed in (
            {**self.splits, "test": self.splits["fit"]},
            {**self.splits, "fit": self.splits["test"], "test": self.splits["fit"]},
        ):
            with tempfile.TemporaryDirectory() as temporary, self.assertRaises(ValueError):
                train(changed, {}, Path(temporary) / "bundle", TrainingConfig(max_rounds=3))
