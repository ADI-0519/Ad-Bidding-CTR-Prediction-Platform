"""Numeric-map deployment parity on tiny trained fixtures, not CTR evidence."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.sparse import csr_matrix

from ctr_platform import model
from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.training import TrainingConfig, train
from tests.support import fixture_splits


class CalibratedBundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.base = cls.root / "base"
        cls.splits = fixture_splits()
        train(cls.splits, {}, cls.base, TrainingConfig(n_features=128, max_rounds=8))

    def test_margin_api_validates_and_matches_native_scoring(self):
        bundle = model.load_bundle(self.base)
        matrix = bundle.encoder.transform([r.features for r in self.splits["test"][:6]])
        expected = bundle.booster.inplace_predict(matrix, predict_type="margin").astype(np.float64)
        with patch.object(
            bundle.booster, "inplace_predict", wraps=bundle.booster.inplace_predict
        ) as call:
            actual = bundle.predict_margins_encoded(matrix)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(actual.dtype, np.float64)
        np.testing.assert_array_equal(actual, expected)
        for bad in (
            csr_matrix((0, 128)),
            csr_matrix((1, 127)),
            np.zeros((1, 128)),
            csr_matrix(([np.inf], ([0], [0])), shape=(1, 128)),
        ):
            with self.subTest(shape=bad.shape), self.assertRaises(ValueError):
                bundle.predict_margins_encoded(bad)

    def test_all_maps_reload_and_use_single_shared_inference_path(self):
        from ctr_platform.calibration import CalibrationMap

        rows = [r.features for r in self.splits["test"][:6]]
        base = model.load_bundle(self.base)
        matrix = base.encoder.transform(rows)
        maps = [
            CalibrationMap("raw"),
            CalibrationMap("sigmoid", (0.8, -0.2)),
            CalibrationMap("beta", (0.8, 1.2, 0.1)),
            CalibrationMap("isotonic", (), (0.0, 0.3, 0.7, 1.0), (0.0, 0.2, 0.8, 1.0)),
        ]
        base_files = {p.name: file_sha256(p) for p in self.base.iterdir()}
        old_probabilities = base.predict(rows)
        for calibration in maps:
            with (
                self.subTest(method=calibration.method),
                tempfile.TemporaryDirectory() as temporary,
            ):
                output = Path(temporary) / "bundle"
                manifest = model.export_calibrated_bundle(
                    self.base, calibration, output, {"test": True}
                )
                self.assertEqual(manifest["format_version"], 2)
                for name in ("encoder.json", "linear.npz", "xgboost.ubj"):
                    self.assertEqual(file_sha256(output / name), base_files[name])
                deployed = model.load_bundle(output)
                expected = calibration.predict(base.predict_margins_encoded(matrix))
                timings = []
                with patch.object(
                    deployed.booster, "inplace_predict", wraps=deployed.booster.inplace_predict
                ) as call:
                    actual = deployed.predict(rows, timing_callback=timings.append)
                self.assertEqual(call.call_count, 1)
                self.assertEqual(len(timings), 1)
                np.testing.assert_array_equal(actual, expected)
                np.testing.assert_array_equal(deployed.predict_encoded(matrix), expected)
                np.testing.assert_allclose(
                    [deployed.predict([row])[0] for row in rows], expected, atol=1e-7, rtol=0
                )
                np.testing.assert_array_equal(
                    deployed.predict(rows, predictor="logistic_regression"),
                    base.predict(rows, predictor="logistic_regression"),
                )
                with self.assertRaises(FileExistsError):
                    model.export_calibrated_bundle(self.base, calibration, output, {})
        self.assertEqual(base_files, {p.name: file_sha256(p) for p in self.base.iterdir()})
        np.testing.assert_array_equal(model.load_bundle(self.base).predict(rows), old_probabilities)

    def test_checksum_consistent_invalid_version_two_map_is_rejected(self):
        from ctr_platform.calibration import CalibrationMap

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "bundle"
            manifest = model.export_calibrated_bundle(self.base, CalibrationMap("raw"), output, {})
            (output / "calibrator.json").write_bytes(
                canonical_json({"format_version": 1, "method": "exec"})
            )
            manifest["files"]["calibrator.json"] = file_sha256(output / "calibrator.json")
            (output / "manifest.json").write_bytes(canonical_json(manifest))
            with self.assertRaises(ValueError):
                model.load_bundle(output)

    def test_version_two_http_predictions_match_shared_bundle(self):
        from fastapi.testclient import TestClient

        from ctr_platform.api import create_app
        from ctr_platform.calibration import CalibrationMap

        rows = [r.features for r in self.splits["test"][:3]]
        maps = [
            CalibrationMap("raw"),
            CalibrationMap("sigmoid", (0.8, -0.2)),
            CalibrationMap("beta", (0.8, 1.2, 0.1)),
            CalibrationMap("isotonic", (), (0.0, 0.5, 1.0), (0.0, 0.3, 1.0)),
        ]
        for calibration in maps:
            with (
                self.subTest(method=calibration.method),
                tempfile.TemporaryDirectory() as temporary,
            ):
                output = Path(temporary) / "bundle"
                model.export_calibrated_bundle(self.base, calibration, output, {})
                deployed = model.load_bundle(output)
                expected = deployed.predict(rows)
                with TestClient(create_app(output, timeout_ms=5000)) as client:
                    response = client.post(
                        "/predict", json={"request_id": "parity", "features": rows}
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["bundle_id"], deployed.bundle_id)
                    np.testing.assert_allclose(
                        response.json()["probabilities"], expected, rtol=0, atol=1e-7
                    )

    def test_export_does_not_publish_after_native_copy_corruption(self):
        from ctr_platform.calibration import CalibrationMap

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "bundle"
            import shutil

            original = shutil.copyfile

            def corrupt(source, target):
                result = original(source, target)
                if Path(source).name == "xgboost.ubj":
                    Path(target).write_bytes(b"corrupted")
                return result

            with (
                patch("ctr_platform.model.shutil.copyfile", side_effect=corrupt),
                self.assertRaises(ValueError),
            ):
                model.export_calibrated_bundle(self.base, CalibrationMap("raw"), output, {})
            self.assertFalse(output.exists())

    def test_export_binds_copied_weights_to_initial_manifest_not_a_transient_replacement(self):
        import shutil

        from ctr_platform.calibration import CalibrationMap

        with tempfile.TemporaryDirectory() as temporary:
            base, output = Path(temporary) / "base", Path(temporary) / "output"
            shutil.copytree(self.base, base)
            before = {name: (base / name).read_bytes() for name in ("manifest.json", "linear.npz")}
            original_load, original_copy = model.load_bundle, shutil.copyfile

            def replace_after_load(path):
                result = original_load(path)
                if Path(path) == base:
                    np.savez_compressed(
                        base / "linear.npz",
                        coefficients=result.coefficients + 1,
                        intercept=result.intercept,
                    )
                    manifest = json.loads(before["manifest.json"])
                    manifest["files"]["linear.npz"] = file_sha256(base / "linear.npz")
                    (base / "manifest.json").write_bytes(canonical_json(manifest))
                return result

            def restore_after_copy(source, target):
                result = original_copy(source, target)
                if Path(source).name == "linear.npz":
                    for name, content in before.items():
                        (base / name).write_bytes(content)
                return result

            with (
                patch("ctr_platform.model.load_bundle", side_effect=replace_after_load),
                patch("ctr_platform.model.shutil.copyfile", side_effect=restore_after_copy),
                self.assertRaises(ValueError),
            ):
                model.export_calibrated_bundle(base, CalibrationMap("raw"), output, {})
            self.assertFalse(output.exists())

    def test_export_rechecks_base_seal_after_staged_native_validation(self):
        import shutil

        from ctr_platform.calibration import CalibrationMap

        with tempfile.TemporaryDirectory() as temporary:
            base, output = Path(temporary) / "base", Path(temporary) / "output"
            shutil.copytree(self.base, base)
            original_load = model.load_bundle

            def mutate_after_staging_validation(path):
                result = original_load(path)
                if Path(path).name == "content":
                    with (base / "manifest.json").open("ab") as stream:
                        stream.write(b"\n")
                return result

            with (
                patch(
                    "ctr_platform.model.load_bundle", side_effect=mutate_after_staging_validation
                ),
                self.assertRaises(ValueError),
            ):
                model.export_calibrated_bundle(base, CalibrationMap("raw"), output, {})
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
