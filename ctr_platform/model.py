"""Checksum-verified native/numeric inference artifacts; never deserialize pickle."""

import hashlib
import json
import re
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


def _parent_artifacts(base_path: Path):
    manifest_bytes = (base_path / "manifest.json").read_bytes()
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes)
    parent = load_bundle(base_path)
    if parent.bundle_id != hashlib.sha256(canonical_json(manifest)).hexdigest():
        raise ValueError("base identity changed during calibrated export")
    return parent, manifest, manifest_hash


def _verify_parent_artifacts(base_path: Path, manifest: dict, manifest_hash: str):
    if file_sha256(base_path / "manifest.json") != manifest_hash or any(
        file_sha256(base_path / name) != digest for name, digest in manifest["files"].items()
    ):
        raise ValueError("base artifacts or manifest changed during calibrated export")


def _copy_parent_file(base_path: Path, staging: Path, name: str, manifest: dict):
    shutil.copyfile(base_path / name, staging / name)
    if file_sha256(staging / name) != manifest["files"][name]:
        raise ValueError(f"base artifact changed during calibrated export: {name}")


def _publish_calibrated_derivative(base_path, calibration, output, report, write_weights):
    base_path, output = Path(base_path), Path(output)
    if output.exists():
        raise FileExistsError(f"experiment already exists: {output}")
    if not isinstance(calibration, CalibrationMap):
        raise TypeError("calibration must be a validated CalibrationMap")
    parent, original, manifest_hash = _parent_artifacts(base_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".calibrated-bundle-", dir=output.parent) as temporary:
        staging = Path(temporary) / "content"
        staging.mkdir()
        _copy_parent_file(base_path, staging, "encoder.json", original)
        derivation, weight_hashes = write_weights(parent, original, staging)
        calibration_bytes = canonical_json(calibration.to_dict())
        report_bytes = canonical_json(
            {
                **report,
                "parent_bundle_id": parent.bundle_id,
                "parent_manifest_sha256": manifest_hash,
                **derivation,
            }
        )
        (staging / "calibrator.json").write_bytes(calibration_bytes)
        (staging / "report.json").write_bytes(report_bytes)
        manifest = {
            "format_version": 2,
            "files": {
                "encoder.json": original["files"]["encoder.json"],
                **weight_hashes,
                "calibrator.json": hashlib.sha256(calibration_bytes).hexdigest(),
                "report.json": hashlib.sha256(report_bytes).hexdigest(),
            },
        }
        (staging / "manifest.json").write_bytes(canonical_json(manifest))
        load_bundle(staging)
        _verify_parent_artifacts(base_path, original, manifest_hash)
        staging.rename(output)
    return manifest


def export_calibrated_bundle(
    base_path: Path | str, calibration: CalibrationMap, output: Path | str, report: dict
) -> dict:
    """Publish a numeric-map derivative without rewriting the frozen weights."""

    def copy_weights(_parent, original, staging):
        for name in ("xgboost.ubj", "linear.npz"):
            _copy_parent_file(Path(base_path), staging, name, original)
        return {}, {name: original["files"][name] for name in ("xgboost.ubj", "linear.npz")}

    return _publish_calibrated_derivative(base_path, calibration, output, report, copy_weights)


def _prefix_rounds(rounds, parent: ModelBundle) -> int:
    total = parent.booster.num_boosted_rounds()
    if type(rounds) is not int or not 1 <= rounds <= total:
        raise ValueError("prefix rounds must be an integer within the parent boosting trajectory")
    return total


def _selection_digest(report: dict) -> str:
    if not isinstance(report, dict):
        raise ValueError("prefix derivation requires report metadata")
    value = report.get("lr_selection_sha256")
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("prefix derivation requires the LR-selection SHA256")
    return value


def _linear_parameters(coefficients, intercept, width):
    if np.ma.isMaskedArray(coefficients) or np.ma.isMaskedArray(intercept):
        raise ValueError("masked prefix linear parameters are not accepted")
    array = np.asarray(coefficients)
    scalar = np.asarray(intercept)
    if (
        array.ndim != 1
        or array.shape != (width,)
        or array.dtype.kind not in "iuf"
        or scalar.shape != ()
        or scalar.dtype.kind not in "iuf"
    ):
        raise ValueError("invalid prefix linear parameter dimensions or numeric types")
    if isinstance(coefficients, (tuple, list)) and any(
        isinstance(v, (bool, np.bool_)) for v in coefficients
    ):
        raise ValueError("prefix linear coefficients cannot contain booleans")
    with np.errstate(over="ignore", invalid="ignore"):
        values = np.array(array, dtype=np.float64, copy=True)
        offset = float(scalar)
    if not np.isfinite(values).all() or not np.isfinite(offset):
        raise ValueError("prefix linear parameters must be finite float64")
    return values, offset


def _write_linear(staging, values, offset):
    # Numeric NPZ entries use a fixed epoch, independent of wall-clock time.
    np.savez_compressed(staging / "linear.npz", coefficients=values, intercept=np.asarray(offset))
    return file_sha256(staging / "linear.npz")


def export_prefix_bundle(
    base_path: Path | str,
    rounds: int,
    calibration: CalibrationMap,
    coefficients: np.ndarray,
    intercept: float,
    output: Path | str,
    report: dict,
) -> dict:
    """Materialize one frozen trajectory prefix, never a retrained tree model."""
    _selection_digest(report)
    if not isinstance(calibration, CalibrationMap) or calibration.method not in ("raw", "sigmoid"):
        raise ValueError("prefix calibration must be raw or sigmoid")

    def prefix_weights(parent, original, staging):
        _prefix_rounds(rounds, parent)
        values, offset = _linear_parameters(coefficients, intercept, parent.encoder.n_features)
        prefix = parent.booster[:rounds]
        prefix.save_model(staging / "xgboost.ubj")
        expected = hashlib.sha256(bytes(prefix.save_raw(raw_format="ubj"))).hexdigest()
        if file_sha256(staging / "xgboost.ubj") != expected:
            raise ValueError("stored tree differs from its actual parent prefix")
        linear_hash = _write_linear(staging, values, offset)
        metadata = {
            "derivation": "frozen_booster_prefix",
            "parent_tree_sha256": original["files"]["xgboost.ubj"],
            "prefix_rounds": rounds,
            "linear_artifact_sha256": linear_hash,
            "lr_selection_sha256": _selection_digest(report),
        }
        return metadata, {"xgboost.ubj": expected, "linear.npz": linear_hash}

    return _publish_calibrated_derivative(base_path, calibration, output, report, prefix_weights)


def verify_prefix_derivation(parent_path: Path | str, candidate_path: Path | str) -> dict:
    """Verify actual serialized prefix/encoder bytes, not just descriptive labels."""
    parent_path, candidate_path = Path(parent_path), Path(candidate_path)
    parent, original, manifest_hash = _parent_artifacts(parent_path)
    candidate = load_bundle(candidate_path)
    report = json.loads((candidate_path / "report.json").read_bytes())
    if not isinstance(report, dict):
        raise ValueError("invalid prefix derivation report")
    rounds = report.get("prefix_rounds")
    total = _prefix_rounds(rounds, parent)
    if (
        report.get("derivation") != "frozen_booster_prefix"
        or report.get("parent_bundle_id") != parent.bundle_id
        or report.get("parent_manifest_sha256") != manifest_hash
        or report.get("parent_tree_sha256") != original["files"]["xgboost.ubj"]
        or candidate.calibrator is None
        or candidate.calibrator.method not in ("raw", "sigmoid")
    ):
        raise ValueError("prefix derivation metadata does not bind the declared parent")
    encoder_hash = file_sha256(candidate_path / "encoder.json")
    linear_hash = file_sha256(candidate_path / "linear.npz")
    expected_tree = hashlib.sha256(
        bytes(parent.booster[:rounds].save_raw(raw_format="ubj"))
    ).hexdigest()
    if (
        encoder_hash != original["files"]["encoder.json"]
        or file_sha256(candidate_path / "xgboost.ubj") != expected_tree
        or report.get("linear_artifact_sha256") != linear_hash
    ):
        raise ValueError("prefix artifact bytes differ from their declared derivation")
    _verify_parent_artifacts(parent_path, original, manifest_hash)
    return {
        "prefix_rounds": rounds,
        "parent_rounds": total,
        "method": candidate.calibrator.method,
        "parent_bundle_id": parent.bundle_id,
        "parent_manifest_sha256": manifest_hash,
        "parent_tree_sha256": original["files"]["xgboost.ubj"],
        "encoder_sha256": encoder_hash,
        "linear_artifact_sha256": linear_hash,
        "lr_selection_sha256": _selection_digest(report),
    }


def export_budget_bundle(
    reference_path,
    trajectory: xgb.Booster,
    rounds: int,
    calibration: CalibrationMap,
    coefficients,
    intercept,
    output,
    report: dict,
) -> dict:
    """Publish a selected new trajectory; the old reference supplies only encoding."""
    _selection_digest(report)
    trial_hash = report.get("training_trial_sha256")
    trial_id = report.get("training_trial_id")
    if not isinstance(trial_hash, str) or re.fullmatch(r"[0-9a-f]{64}", trial_hash) is None:
        raise ValueError("budget export requires the training-trial SHA256")
    if not isinstance(trial_id, str) or re.fullmatch(r"xgboost-[0-9]{4}", trial_id) is None:
        raise ValueError("budget export requires the declared training-trial identity")
    if not isinstance(trajectory, xgb.Booster) or type(rounds) is not int:
        raise ValueError("budget export requires a native trajectory and integer budget")
    total = trajectory.num_boosted_rounds()
    if (
        not 1 <= rounds <= total <= 400
        or not isinstance(calibration, CalibrationMap)
        or calibration.method not in ("raw", "sigmoid")
    ):
        raise ValueError("invalid trajectory budget or calibration method")

    def selected_weights(reference, _original, staging):
        if trajectory.num_features() != reference.encoder.n_features:
            raise ValueError("new trajectory feature dimension differs from its encoder reference")
        values, offset = _linear_parameters(coefficients, intercept, reference.encoder.n_features)
        selected = trajectory[:rounds]
        selected.save_model(staging / "xgboost.ubj")
        tree_hash = hashlib.sha256(bytes(selected.save_raw(raw_format="ubj"))).hexdigest()
        if file_sha256(staging / "xgboost.ubj") != tree_hash:
            raise ValueError("stored budget model differs from its selected training trajectory")
        linear_hash = _write_linear(staging, values, offset)
        return {
            "derivation": "budget_selected_trajectory",
            "reference_role": "encoder_only",
            "round_budget": rounds,
            "trajectory_rounds": total,
            "trajectory_sha256": hashlib.sha256(
                bytes(trajectory.save_raw(raw_format="ubj"))
            ).hexdigest(),
            "training_trial_sha256": trial_hash,
            "training_trial_id": trial_id,
            "lr_selection_sha256": _selection_digest(report),
            "linear_artifact_sha256": linear_hash,
        }, {"xgboost.ubj": tree_hash, "linear.npz": linear_hash}

    return _publish_calibrated_derivative(
        reference_path, calibration, output, report, selected_weights
    )


def verify_budget_derivation(
    reference_path, candidate_path, trajectory_path, training_trial_sha256
):
    reference_path, candidate_path, trajectory_path = map(
        Path, (reference_path, candidate_path, trajectory_path)
    )
    reference, original, manifest_hash = _parent_artifacts(reference_path)
    manifest_bytes = (candidate_path / "manifest.json").read_bytes()
    candidate_manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes)
    report_bytes = (candidate_path / "report.json").read_bytes()
    if hashlib.sha256(report_bytes).hexdigest() != manifest["files"]["report.json"]:
        raise ValueError("budget candidate metadata checksum differs")
    metadata = json.loads(report_bytes)
    bundle = load_bundle(candidate_path)
    if bundle.bundle_id != hashlib.sha256(canonical_json(manifest)).hexdigest():
        raise ValueError("budget candidate identity changed during loading")
    trajectory_hash = file_sha256(trajectory_path)
    trajectory = xgb.Booster(params={"nthread": 1})
    trajectory.load_model(trajectory_path)
    rounds = metadata.get("round_budget")
    total = trajectory.num_boosted_rounds()
    if (
        type(rounds) is not int
        or not 1 <= rounds <= total <= 400
        or metadata.get("derivation") != "budget_selected_trajectory"
        or metadata.get("reference_role") != "encoder_only"
        or metadata.get("parent_bundle_id") != reference.bundle_id
        or metadata.get("parent_manifest_sha256") != manifest_hash
        or metadata.get("trajectory_rounds") != total
        or metadata.get("trajectory_sha256") != trajectory_hash
        or metadata.get("training_trial_sha256") != training_trial_sha256
        or not isinstance(metadata.get("training_trial_id"), str)
        or re.fullmatch(r"xgboost-[0-9]{4}", metadata["training_trial_id"]) is None
        or bundle.calibrator is None
        or bundle.calibrator.method not in ("raw", "sigmoid")
    ):
        raise ValueError("budget derivation does not bind the selected trajectory/reference")
    tree_hash = hashlib.sha256(bytes(trajectory[:rounds].save_raw(raw_format="ubj"))).hexdigest()
    linear_hash = file_sha256(candidate_path / "linear.npz")
    if (
        file_sha256(candidate_path / "encoder.json") != original["files"]["encoder.json"]
        or file_sha256(candidate_path / "xgboost.ubj") != tree_hash
        or metadata.get("linear_artifact_sha256") != linear_hash
        or file_sha256(trajectory_path) != trajectory_hash
        or file_sha256(candidate_path / "manifest.json") != candidate_manifest_hash
        or any(
            file_sha256(candidate_path / name) != digest
            for name, digest in manifest["files"].items()
        )
    ):
        raise ValueError("budget artifact bytes differ from the selected native trajectory")
    _verify_parent_artifacts(reference_path, original, manifest_hash)
    return {
        **metadata,
        "bundle_id": bundle.bundle_id,
        "method": bundle.calibrator.method,
        "encoder_sha256": original["files"]["encoder.json"],
    }
