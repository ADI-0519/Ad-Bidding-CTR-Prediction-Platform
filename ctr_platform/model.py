"""Checksum-verified native/numeric inference artifacts; never deserialize pickle."""

import hashlib
import json
import shutil
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import xgboost as xgb
from scipy.sparse import csr_matrix
from scipy.special import expit

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.calibration import CalibrationMap
from ctr_platform.features import FeatureEncoder, FeatureRow
from ctr_platform.telemetry import PredictionTiming

ARTIFACT_FILES = ("encoder.json", "xgboost.ubj", "linear.npz", "calibrator.json", "report.json")


@dataclass(frozen=True)
class ModelBundle:
    encoder: FeatureEncoder
    booster: xgb.Booster
    coefficients: np.ndarray
    intercept: float
    calibration_slope: float
    calibration_intercept: float
    bundle_id: str
    calibrator: CalibrationMap | None = None

    @property
    def feature_schema(self) -> dict[str, str]:
        return dict(self.encoder.schema)

    def validate_row(self, row: FeatureRow) -> None:
        self.encoder.validate_row(row)

    def predict(
        self,
        rows: Sequence[FeatureRow],
        *,
        predictor: Literal["xgboost", "xgboost_raw", "logistic_regression"] = "xgboost",
        timing_callback: Callable[[PredictionTiming], None] | None = None,
    ) -> np.ndarray:
        transform_started = time.perf_counter_ns() if timing_callback is not None else 0
        matrix = self.encoder.transform(rows)
        transform_finished = time.perf_counter_ns() if timing_callback is not None else 0
        return self._score_matrix(
            matrix,
            predictor=predictor,
            timing_callback=timing_callback,
            transform_started=transform_started,
            transform_finished=transform_finished,
        )

    def predict_encoded(
        self,
        matrix: csr_matrix,
        *,
        predictor: Literal["xgboost", "xgboost_raw", "logistic_regression"] = "xgboost",
    ) -> np.ndarray:
        """Score shared-encoder CSR rows offline without another feature transform.

        The caller owns encoded feature-contract identity. This is not a network
        endpoint accepting arbitrary encoded requests.
        """
        self._validate_encoded(matrix)
        return self._score_matrix(matrix, predictor=predictor)

    def _validate_encoded(self, matrix: csr_matrix) -> None:
        if (
            not isinstance(matrix, csr_matrix)
            or matrix.shape[0] < 1
            or matrix.shape[1] != self.encoder.n_features
        ):
            raise ValueError("encoded rows must be nonempty CSR with the bundle feature dimension")
        if not np.isfinite(matrix.data).all():
            raise ValueError("encoded feature values must be finite")

    def _margins(self, matrix: csr_matrix, predictor: str) -> np.ndarray:
        if predictor == "logistic_regression":
            return matrix @ self.coefficients + self.intercept
        if predictor in ("xgboost", "xgboost_raw"):
            return self.booster.inplace_predict(matrix, predict_type="margin")
        raise ValueError(f"unknown predictor: {predictor!r}")

    def predict_margins_encoded(self, matrix: csr_matrix) -> np.ndarray:
        """One frozen-booster pass for offline map fitting; caller owns encoder identity."""
        self._validate_encoded(matrix)
        margins = np.asarray(self._margins(matrix, "xgboost_raw"), dtype=np.float64)
        if margins.shape != (matrix.shape[0],) or not np.isfinite(margins).all():
            raise ValueError("model produced invalid margins")
        return margins

    def _score_matrix(
        self,
        matrix: csr_matrix,
        *,
        predictor: str,
        timing_callback: Callable[[PredictionTiming], None] | None = None,
        transform_started: int = 0,
        transform_finished: int = 0,
    ) -> np.ndarray:
        """The only LR/tree/calibration inference implementation."""
        margins = self._margins(matrix, predictor)
        model_finished = time.perf_counter_ns() if timing_callback is not None else 0
        if predictor == "xgboost" and self.calibrator is not None:
            probabilities = self.calibrator.predict(margins)
        elif predictor == "xgboost":
            margins = (
                self.calibration_slope * margins.astype(np.float64) + self.calibration_intercept
            )
            probabilities = expit(margins)
        else:
            # Version-one artifacts keep their original raw float32 convention.
            probabilities = expit(margins.astype(np.float64) if self.calibrator else margins)
        probabilities = np.asarray(probabilities, dtype=np.float64)
        if probabilities.shape != (matrix.shape[0],) or not np.isfinite(probabilities).all():
            raise ValueError("model produced invalid probabilities")
        if timing_callback is not None:
            timing_callback(
                PredictionTiming(
                    matrix.shape[0],
                    transform_started,
                    transform_finished,
                    transform_finished,
                    model_finished,
                    time.perf_counter_ns(),
                )
            )
        return probabilities


def load_bundle(path: Path | str) -> ModelBundle:
    directory = Path(path)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if (
        not isinstance(manifest, dict)
        or type(manifest.get("format_version")) is not int
        or manifest["format_version"] not in (1, 2)
        or not isinstance(manifest.get("files"), dict)
        or set(manifest["files"]) != set(ARTIFACT_FILES)
    ):
        raise ValueError("unsupported or incomplete bundle manifest")
    for name, expected in manifest["files"].items():
        if file_sha256(directory / name) != expected:
            raise ValueError(f"bundle checksum mismatch: {name}")

    encoder = FeatureEncoder.from_dict(
        json.loads((directory / "encoder.json").read_text(encoding="utf-8"))
    )
    calibrator = json.loads((directory / "calibrator.json").read_text(encoding="utf-8"))
    calibration_map = None
    calibration = np.array([1.0, 0.0])
    if manifest["format_version"] == 1:
        calibration = np.asarray([calibrator["slope"], calibrator["intercept"]], dtype=np.float64)
        if calibration.shape != (2,) or not np.isfinite(calibration).all():
            raise ValueError("invalid calibration parameters")
    else:
        calibration_map = CalibrationMap.from_dict(calibrator)
    with np.load(directory / "linear.npz", allow_pickle=False) as linear:
        coefficients = np.array(linear["coefficients"], dtype=np.float64)
        intercept_array = np.asarray(linear["intercept"], dtype=np.float64)
    if coefficients.shape != (encoder.n_features,) or intercept_array.shape != ():
        raise ValueError("invalid linear model shape")
    if not np.isfinite(coefficients).all() or not np.isfinite(intercept_array):
        raise ValueError("invalid linear model parameters")
    coefficients.flags.writeable = False
    booster = xgb.Booster(params={"nthread": 1})
    booster.load_model(directory / "xgboost.ubj")
    if booster.num_features() != encoder.n_features:
        raise ValueError("model feature dimension differs from encoder")
    return ModelBundle(
        encoder=encoder,
        booster=booster,
        coefficients=coefficients,
        intercept=float(intercept_array),
        calibration_slope=float(calibration[0]),
        calibration_intercept=float(calibration[1]),
        bundle_id=hashlib.sha256(canonical_json(manifest)).hexdigest(),
        calibrator=calibration_map,
    )


def export_calibrated_bundle(
    base_path: Path | str,
    calibration: CalibrationMap,
    output: Path | str,
    report: dict,
) -> dict:
    """Publish a numeric-map derivative without rewriting the frozen model weights."""
    base_path, output = Path(base_path), Path(output)
    if output.exists():
        raise FileExistsError(f"experiment already exists: {output}")
    if not isinstance(calibration, CalibrationMap):
        raise TypeError("calibration must be a validated CalibrationMap")
    manifest_bytes = (base_path / "manifest.json").read_bytes()
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    original = json.loads(manifest_bytes)
    parent = load_bundle(base_path)
    if parent.bundle_id != hashlib.sha256(canonical_json(original)).hexdigest():
        raise ValueError("base identity changed during calibrated export")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".calibrated-bundle-", dir=output.parent) as temporary:
        staging = Path(temporary) / "content"
        staging.mkdir()
        for name in ("encoder.json", "xgboost.ubj", "linear.npz"):
            shutil.copyfile(base_path / name, staging / name)
            if file_sha256(staging / name) != original["files"][name]:
                raise ValueError(f"base artifact changed during calibrated export: {name}")
        (staging / "calibrator.json").write_bytes(canonical_json(calibration.to_dict()))
        (staging / "report.json").write_bytes(
            canonical_json(
                {
                    **report,
                    "parent_bundle_id": parent.bundle_id,
                    "parent_manifest_sha256": manifest_hash,
                }
            )
        )
        manifest = {
            "format_version": 2,
            "files": {name: file_sha256(staging / name) for name in ARTIFACT_FILES},
        }
        (staging / "manifest.json").write_bytes(canonical_json(manifest))
        load_bundle(staging)  # Validate the exact published schema and native dimensions.
        if file_sha256(base_path / "manifest.json") != manifest_hash:
            raise ValueError("base manifest changed during calibrated export")
        staging.rename(output)
    return manifest
