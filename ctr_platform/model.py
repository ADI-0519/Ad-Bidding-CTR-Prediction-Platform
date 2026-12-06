"""Checksum-verified native/numeric inference artifacts; never deserialize pickle."""

import hashlib
import json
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
        if (
            not isinstance(matrix, csr_matrix)
            or matrix.shape[0] < 1
            or matrix.shape[1] != self.encoder.n_features
        ):
            raise ValueError("encoded rows must be nonempty CSR with the bundle feature dimension")
        if not np.isfinite(matrix.data).all():
            raise ValueError("encoded feature values must be finite")
        return self._score_matrix(matrix, predictor=predictor)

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
        if predictor == "logistic_regression":
            margins = matrix @ self.coefficients + self.intercept
        elif predictor in ("xgboost", "xgboost_raw"):
            margins = self.booster.inplace_predict(matrix, predict_type="margin")
        else:
            raise ValueError(f"unknown predictor: {predictor!r}")
        model_finished = time.perf_counter_ns() if timing_callback is not None else 0
        if predictor == "xgboost":
            margins = (
                self.calibration_slope * margins.astype(np.float64) + self.calibration_intercept
            )
        probabilities = expit(margins)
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
        or manifest["format_version"] != 1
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
    calibration = np.asarray([calibrator["slope"], calibrator["intercept"]], dtype=np.float64)
    if calibration.shape != (2,) or not np.isfinite(calibration).all():
        raise ValueError("invalid calibration parameters")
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
    )
