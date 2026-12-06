"""Chronological baseline selection, held-out calibration, and native bundle export."""

import platform
import tempfile
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path

import numpy as np
import xgboost as xgb
from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.data import Record, validate_splits
from ctr_platform.features import FeatureEncoder
from ctr_platform.model import ARTIFACT_FILES


@dataclass(frozen=True)
class TrainingConfig:
    n_features: int = 65_536
    max_rounds: int = 200
    early_stopping_rounds: int = 15
    threads: int = 1
    seed: int = 42

    def __post_init__(self) -> None:
        for name in ("n_features", "max_rounds", "early_stopping_rounds", "threads"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")


def evaluate(labels: np.ndarray, probabilities: np.ndarray) -> dict:
    bins = []
    indices = np.minimum((probabilities * 10).astype(int), 9)
    for index in range(10):
        mask = indices == index
        count = int(mask.sum())
        bins.append(
            {
                "lower": index / 10,
                "upper": (index + 1) / 10,
                "count": count,
                "mean_probability": float(probabilities[mask].mean()) if count else None,
                "observed_rate": float(labels[mask].mean()) if count else None,
            }
        )
    ece = sum(
        item["count"] * abs(item["mean_probability"] - item["observed_rate"])
        for item in bins
        if item["count"]
    ) / len(labels)
    return {
        "log_loss": float(log_loss(labels, probabilities)),
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "average_precision": float(average_precision_score(labels, probabilities)),
        "brier_score": float(brier_score_loss(labels, probabilities)),
        "observed_ctr": float(labels.mean()),
        "mean_probability": float(probabilities.mean()),
        "ece_10_uniform_bins": float(ece),
        "calibration_bins": bins,
    }


def train(
    splits: dict[str, list[Record]],
    data_manifest: dict,
    output_dir: Path | str,
    config: TrainingConfig = TrainingConfig(),
) -> dict:
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(f"experiment already exists: {output}")
    validate_splits(splits)
    for name, records in splits.items():
        if {record.label for record in records} != {0, 1}:
            raise ValueError(f"{name} requires nonempty data with both label classes")

    encoder = FeatureEncoder.fit(
        [record.features for record in splits["fit"]], n_features=config.n_features
    )
    matrices = {
        name: encoder.transform([record.features for record in records])
        for name, records in splits.items()
    }
    labels = {
        name: np.asarray([record.label for record in records], dtype=np.int32)
        for name, records in splits.items()
    }
    candidates = []
    for strength in (0.1, 1.0, 10.0):
        linear = LogisticRegression(
            C=strength, solver="liblinear", max_iter=500, random_state=config.seed
        )
        linear.fit(matrices["fit"], labels["fit"])
        tune_loss = float(log_loss(labels["tune"], linear.predict_proba(matrices["tune"])[:, 1]))
        candidates.append((tune_loss, strength, linear))
    _, selected_c, linear = min(candidates, key=lambda candidate: candidate[0])

    fit_matrix = xgb.DMatrix(matrices["fit"], label=labels["fit"], nthread=config.threads)
    tune_matrix = xgb.DMatrix(matrices["tune"], label=labels["tune"], nthread=config.threads)
    xgboost_parameters = {
        "objective": "binary:logistic",
        "eval_metric": "logloss",
        "tree_method": "hist",
        "max_depth": 4,
        "eta": 0.1,
        "min_child_weight": 5,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "lambda": 1.0,
        "nthread": config.threads,
        "seed": config.seed,
    }
    booster = xgb.train(
        xgboost_parameters,
        fit_matrix,
        num_boost_round=config.max_rounds,
        evals=[(tune_matrix, "tune")],
        early_stopping_rounds=config.early_stopping_rounds,
        verbose_eval=False,
    )
    booster = booster[: booster.best_iteration + 1]
    calibration_margins = booster.inplace_predict(matrices["calibrate"], predict_type="margin")
    calibrator = LogisticRegression(C=1e6, solver="lbfgs", max_iter=500, random_state=config.seed)
    calibrator.fit(calibration_margins.reshape(-1, 1), labels["calibrate"])
    slope, intercept = float(calibrator.coef_[0, 0]), float(calibrator.intercept_[0])

    margins = booster.inplace_predict(matrices["test"], predict_type="margin")
    predictions = {
        "constant": np.full(len(labels["test"]), labels["fit"].mean()),
        "logistic_regression": linear.predict_proba(matrices["test"])[:, 1],
        "xgboost_raw": expit(margins),
        "xgboost": expit(slope * margins.astype(np.float64) + intercept),
    }
    report = {
        "format_version": 1,
        "data": data_manifest,
        "training_config": asdict(config),
        "runtime": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("numpy", "scipy", "scikit-learn", "xgboost")},
        },
        "effective_parameters": {
            "xgboost": xgboost_parameters,
            "logistic_regression": linear.get_params(),
            "calibrator": calibrator.get_params(),
        },
        "source_files": {
            name: file_sha256(Path(__file__).with_name(name))
            for name in ("data.py", "features.py", "model.py", "training.py", "artifacts.py")
        },
        "lr_tune_candidates": [{"C": c, "log_loss": loss} for loss, c, _ in candidates],
        "selected_lr_C": selected_c,
        "boosting_rounds": booster.num_boosted_rounds(),
        "test_metrics": {
            name: evaluate(labels["test"], values) for name, values in predictions.items()
        },
        "limitations": [
            "point estimates only; no uncertainty intervals",
            "released-sample CTR, not population CTR",
            "not a serving-capacity benchmark",
        ],
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".bundle-", dir=output.parent) as temporary:
        staging = Path(temporary) / "content"
        staging.mkdir()
        (staging / "encoder.json").write_bytes(canonical_json(encoder.to_dict()))
        (staging / "calibrator.json").write_bytes(
            canonical_json({"slope": slope, "intercept": intercept})
        )
        (staging / "report.json").write_bytes(canonical_json(report))
        booster.save_model(staging / "xgboost.ubj")
        np.savez_compressed(
            staging / "linear.npz", coefficients=linear.coef_[0], intercept=linear.intercept_[0]
        )
        manifest = {
            "format_version": 1,
            "files": {name: file_sha256(staging / name) for name in ARTIFACT_FILES},
        }
        (staging / "manifest.json").write_bytes(canonical_json(manifest))
        staging.rename(output)
    return report
