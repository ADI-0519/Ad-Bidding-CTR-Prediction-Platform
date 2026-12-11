"""Chronological baseline selection, held-out calibration, and native bundle export."""

import copy
import math
import platform
import tempfile
import time
import warnings
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from types import MappingProxyType

import numpy as np
import xgboost as xgb
from scipy.sparse import csr_matrix
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.data import Record, validate_development_splits, validate_splits
from ctr_platform.features import FeatureEncoder
from ctr_platform.model import ARTIFACT_FILES, ModelBundle

LR_FIT_SETTINGS = MappingProxyType(
    {
        "solver": "liblinear",
        "max_iter": 1000,
        "tol": 1e-6,
        "fit_intercept": True,
        "intercept_scaling": 1,
        "dual": False,
        "class_weight": None,
        "warm_start": False,
        "l1_ratio": 0.0,
    }
)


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
        if type(self.seed) is not int or not 0 <= self.seed < 2**32:
            raise ValueError("seed must be an integer within [0,2**32)")


def _binary_labels(labels) -> np.ndarray:
    if np.ma.isMaskedArray(labels):
        raise ValueError("masked labels are not accepted")
    labels_array = np.asarray(labels)
    if labels_array.ndim != 1 or not labels_array.size:
        raise ValueError("labels require a nonempty 1D vector")
    if labels_array.dtype.kind not in "iu" or not np.isin(labels_array, [0, 1]).all():
        raise ValueError("labels must be binary integers, not booleans or floats")
    if not isinstance(labels, np.ndarray) and any(
        isinstance(value, (bool, np.bool_)) for value in labels
    ):
        raise ValueError("boolean labels are not accepted")
    return labels_array.astype(np.int32, copy=False)


def validate_predictions(labels, probabilities) -> tuple[np.ndarray, np.ndarray]:
    """One metric boundary: strict binary labels and explicit float64 probabilities."""
    labels_array, values = _binary_labels(labels), np.asarray(probabilities)
    if (
        labels_array.ndim != 1
        or values.ndim != 1
        or not labels_array.size
        or labels_array.shape != values.shape
    ):
        raise ValueError("labels and probabilities require matching nonempty 1D shapes")
    if values.dtype.kind not in "iuf":
        raise ValueError("probabilities must be numeric, not booleans")
    # Mixed Python lists otherwise silently coerce bools to int/float in NumPy.
    if not isinstance(probabilities, np.ndarray) and any(
        isinstance(value, (bool, np.bool_)) for value in probabilities
    ):
        raise ValueError("boolean probabilities are not accepted")
    values = values.astype(np.float64, copy=False)
    if not np.isfinite(values).all() or not ((0 <= values) & (values <= 1)).all():
        raise ValueError("probabilities must be finite and within [0,1]")
    return labels_array.astype(np.int32, copy=False), values


def binary_log_losses(labels, probabilities) -> np.ndarray:
    """Per-row losses with the same explicit float64 clipping as aggregate metrics."""
    labels, probabilities = validate_predictions(labels, probabilities)
    epsilon = np.finfo(np.float64).eps
    bounded = np.clip(probabilities, epsilon, 1 - epsilon)
    return -(labels * np.log(bounded) + (1 - labels) * np.log1p(-bounded))


def evaluate(labels: np.ndarray, probabilities: np.ndarray) -> dict:
    labels, probabilities = validate_predictions(labels, probabilities)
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
        "count": len(labels),
        "positive_count": int(labels.sum()),
        "log_loss": float(binary_log_losses(labels, probabilities).mean()),
        "roc_auc": float(roc_auc_score(labels, probabilities))
        if len(np.unique(labels)) == 2
        else None,
        "average_precision": float(average_precision_score(labels, probabilities))
        if labels.any()
        else None,
        "brier_score": float(brier_score_loss(labels, probabilities)),
        "observed_ctr": float(labels.mean()),
        "mean_probability": float(probabilities.mean()),
        "ece_10_uniform_bins": float(ece),
        "calibration_bins": bins,
    }


@dataclass(frozen=True)
class FittedModels:
    encoder: FeatureEncoder
    booster: xgb.Booster
    linear: LogisticRegression
    slope: float
    intercept: float
    fit_prevalence: float
    report: dict

    def to_bundle(self) -> ModelBundle:
        coefficients = np.array(self.linear.coef_[0], dtype=np.float64, copy=True)
        coefficients.flags.writeable = False
        return ModelBundle(
            self.encoder,
            self.booster,
            coefficients,
            float(self.linear.intercept_[0]),
            self.slope,
            self.intercept,
            "development",
        )


class _CpuBudget:
    def __init__(self, seconds: float):
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, (int, float))
            or not math.isfinite(seconds)
            or seconds <= 0
        ):
            raise ValueError("CPU budget must be a positive finite number")
        self.seconds, self.started = float(seconds), time.process_time()

    def elapsed(self) -> float:
        return time.process_time() - self.started

    def check(self) -> None:
        if self.elapsed() >= self.seconds:
            raise TimeoutError(
                "development CPU budget exhausted; no partial-grid winner is published"
            )


class _BudgetCallback(xgb.callback.TrainingCallback):
    def __init__(self, budget: _CpuBudget):
        self.budget = budget

    def before_training(self, model):
        self.budget.check()
        return model

    def before_iteration(self, model, epoch, evals_log):
        self.budget.check()
        return False

    def after_iteration(self, model, epoch, evals_log):
        self.budget.check()
        return False

    def after_training(self, model):
        self.budget.check()
        return model


def _base_parameters(config: TrainingConfig) -> dict:
    return {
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


def _validate_lr_cs(lr_cs):
    if (
        not lr_cs
        or len(lr_cs) > 128
        or any(
            isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c) or c <= 0
            for c in lr_cs
        )
    ):
        raise ValueError(
            "LR candidates must be a bounded nonempty list of positive finite C values"
        )
    return tuple(float(value) for value in lr_cs)


def _trial_runner(budget, trials, progress_callback):
    def run_trial(family: str, index: int, parameters: dict, operation):
        started = time.process_time()
        event = {
            "trial_id": f"{family}-{index:04d}",
            "family": family,
            "parameters": copy.deepcopy(parameters),
            "tune_log_loss": None,
        }
        try:
            budget.check()
            with warnings.catch_warnings():
                warnings.simplefilter("error", ConvergenceWarning)
                model, loss, extra = operation()
            budget.check()
            if not math.isfinite(loss):
                raise ValueError("trial produced nonfinite tune log loss")
        except Exception as error:
            event.update(
                status="failed",
                error_type=type(error).__name__,
                error=str(error),
                elapsed_cpu_seconds=time.process_time() - started,
                cumulative_cpu_seconds=budget.elapsed(),
            )
            if progress_callback is not None:
                progress_callback(copy.deepcopy(event))
            raise
        event.update(
            status="completed",
            tune_log_loss=float(loss),
            **extra,
            elapsed_cpu_seconds=time.process_time() - started,
            cumulative_cpu_seconds=budget.elapsed(),
        )
        trials.append(event)
        if progress_callback is not None:
            progress_callback(copy.deepcopy(event))
        return model, float(loss)

    return run_trial


def _select_logistic(
    fit_matrix, fit_labels, tune_matrix, tune_labels, cs, seed, run_trial, settings
):
    linear = None
    lr_loss, selected_c = math.inf, None
    for index, strength in enumerate(cs):
        parameters = {"C": float(strength), **settings, "random_state": seed}

        def fit_linear(parameters=parameters):
            model = LogisticRegression(**parameters).fit(fit_matrix, fit_labels)
            loss = float(
                binary_log_losses(tune_labels, model.predict_proba(tune_matrix)[:, 1]).mean()
            )
            return model, loss, {}

        candidate, loss = run_trial("logistic_regression", index, parameters, fit_linear)
        if loss < lr_loss:
            linear, lr_loss, selected_c = candidate, loss, float(strength)

    return linear, lr_loss, selected_c


def _encoded_labels(fit_matrix, fit_labels, tune_matrix, tune_labels):
    labels = []
    for name, matrix, target in (
        ("fit", fit_matrix, fit_labels),
        ("tune", tune_matrix, tune_labels),
    ):
        if (
            not isinstance(matrix, csr_matrix)
            or min(matrix.shape) < 1
            or matrix.data.dtype.kind not in "iuf"
            or not np.isfinite(matrix.data).all()
        ):
            raise ValueError(f"{name} requires nonempty finite numeric CSR features")
        checked = _binary_labels(target)
        if checked.size != matrix.shape[0] or set(checked) != {0, 1}:
            raise ValueError(f"{name} labels must match rows and contain both classes")
        labels.append(checked)
    if fit_matrix.shape[1] != tune_matrix.shape[1]:
        raise ValueError("fit/tune feature dimensions differ")
    return labels


def fit_logistic_baseline(
    fit_matrix: csr_matrix,
    fit_labels,
    tune_matrix: csr_matrix,
    tune_labels,
    cs: Sequence[float] = (0.001, 0.01, 0.1, 1, 10),
    seed: int = 20261210,
    cpu_budget_seconds: float = 1800,
    *,
    progress_callback: Callable[[dict], None] | None = None,
) -> tuple[np.ndarray, float, float, list[dict]]:
    """Select one fixed-grid LR comparator from development-only encoded roles."""
    budget = _CpuBudget(cpu_budget_seconds)
    cs = _validate_lr_cs(cs)
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("seed must be an integer within [0,2**32)")
    if progress_callback is not None and not callable(progress_callback):
        raise ValueError("progress_callback must be callable")
    labels = _encoded_labels(fit_matrix, fit_labels, tune_matrix, tune_labels)
    trials = []
    linear, _loss, selected = _select_logistic(
        fit_matrix,
        labels[0],
        tune_matrix,
        labels[1],
        cs,
        seed,
        _trial_runner(budget, trials, progress_callback),
        dict(LR_FIT_SETTINGS),
    )
    budget.check()
    coefficients = np.array(linear.coef_[0], dtype=np.float64, copy=True)
    intercept = float(linear.intercept_[0])
    if (
        coefficients.shape != (fit_matrix.shape[1],)
        or not np.isfinite(coefficients).all()
        or not math.isfinite(intercept)
    ):
        raise ValueError("LR selected invalid numeric parameters")
    coefficients.flags.writeable = False
    return coefficients, intercept, selected, trials


def _xgboost_grid(xgboost_grid):
    grid = (
        [{"max_depth": 4, "min_child_weight": 5, "eta": 0.1}]
        if xgboost_grid is None
        else list(xgboost_grid)
    )
    if not grid or len(grid) > 12:
        raise ValueError("XGBoost grid requires 1-12 declared candidates")
    for item in grid:
        if not isinstance(item, dict) or set(item) - {"max_depth", "min_child_weight", "eta"}:
            raise ValueError("XGBoost grid may vary only depth, child weight and eta")
        for name, value in item.items():
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError(f"invalid XGBoost {name}")
            if name == "max_depth" and (type(value) is not int or not 1 <= value <= 16):
                raise ValueError("XGBoost max_depth must be an integer within [1,16]")
            if name == "min_child_weight" and value < 0 or name == "eta" and not 0 < value <= 1:
                raise ValueError(f"invalid XGBoost {name}")
    return [dict(item) for item in grid]


@dataclass(frozen=True)
class BudgetSelection:
    budgets: tuple[int, ...]
    trajectories: tuple[xgb.Booster, ...]
    selected_indices: dict[int, int]
    trials: list[dict]


def fit_budget_boosters(
    fit_matrix: csr_matrix,
    fit_labels,
    tune_matrix: csr_matrix,
    tune_labels,
    config: TrainingConfig = TrainingConfig(max_rounds=400, seed=20261206),
    *,
    budgets: Sequence[int] = (25, 100, 200, 400),
    xgboost_grid: Sequence[dict] | None = None,
    cpu_budget_seconds: float = 1800,
    progress_callback: Callable[[dict], None] | None = None,
) -> BudgetSelection:
    """Tune each exact round count across shared fresh training trajectories."""
    from ctr_platform.calibration import CalibrationMap

    budget = _CpuBudget(cpu_budget_seconds)
    if (
        not isinstance(budgets, (tuple, list))
        or not 1 <= len(budgets) <= 8
        or any(type(n) is not int or not 1 <= n <= 400 for n in budgets)
        or list(budgets) != sorted(set(budgets))
        or budgets[-1] != config.max_rounds
    ):
        raise ValueError(
            "budgets must be distinct increasing positive integers ending at max_rounds, at most 400"
        )
    budgets = tuple(budgets)
    if progress_callback is not None and not callable(progress_callback):
        raise ValueError("progress_callback must be callable")
    labels = _encoded_labels(fit_matrix, fit_labels, tune_matrix, tune_labels)
    if config.threads != 1 or config.n_features != fit_matrix.shape[1]:
        raise ValueError("budget selection requires one native thread and matching encoded width")
    default = [
        {"max_depth": depth, "eta": eta, "min_child_weight": 5}
        for depth in (2, 4, 6)
        for eta in (0.05, 0.1, 0.2, 0.3)
    ]
    grid = _xgboost_grid(default if xgboost_grid is None else xgboost_grid)
    dfit = xgb.DMatrix(fit_matrix, label=labels[0], nthread=1)
    trials, trajectories = [], []
    run_trial = _trial_runner(budget, trials, progress_callback)
    raw = CalibrationMap("raw")
    for index, overrides in enumerate(grid):
        parameters = {**_base_parameters(config), **overrides}

        def fit_trajectory(parameters=parameters):
            full = xgb.train(
                parameters,
                dfit,
                num_boost_round=config.max_rounds,
                callbacks=[_BudgetCallback(budget)],
                verbose_eval=False,
            )
            if full.num_boosted_rounds() != config.max_rounds:
                raise ValueError("training did not return the exact full trajectory")
            losses = {}
            for rounds in budgets:
                probabilities = raw.predict(
                    full[:rounds].inplace_predict(tune_matrix, predict_type="margin")
                )
                loss = float(binary_log_losses(labels[1], probabilities).mean())
                if not math.isfinite(loss):
                    raise ValueError("nonfinite budget tune log loss")
                losses[str(rounds)] = loss
                budget.check()
            return (
                full,
                losses[str(config.max_rounds)],
                {
                    "budget_tune_log_loss": losses,
                    "boosting_rounds": config.max_rounds,
                    "training_scope": "fresh_fixed_parameter_trajectory_shared_across_budgets",
                },
            )

        full, _loss = run_trial("xgboost", index, parameters, fit_trajectory)
        trajectories.append(full)
    budget.check()
    winners = {
        n: min(range(len(trials)), key=lambda i: trials[i]["budget_tune_log_loss"][str(n)])
        for n in budgets
    }
    return BudgetSelection(budgets, tuple(trajectories), winners, trials)


def fit_development(
    fit_records: list[Record],
    tune_records: list[Record],
    calibration_records: list[Record],
    config: TrainingConfig = TrainingConfig(),
    *,
    lr_cs: Sequence[float] = (0.1, 1.0, 10.0),
    xgboost_grid: Sequence[dict] | None = None,
    cpu_budget_seconds: float = 7200,
    progress_callback: Callable[[dict], None] | None = None,
) -> FittedModels:
    """Select from development roles only; this function cannot receive test rows."""
    budget = _CpuBudget(cpu_budget_seconds)
    lr_cs = _validate_lr_cs(lr_cs)
    grid = _xgboost_grid(xgboost_grid)
    if progress_callback is not None and not callable(progress_callback):
        raise ValueError("progress_callback must be callable")
    splits = {"fit": fit_records, "tune": tune_records, "calibrate": calibration_records}
    validate_development_splits(splits)
    for name, records in splits.items():
        if {record.label for record in records} != {0, 1}:
            raise ValueError(f"{name} requires both label classes")
    features = {name: [record.features for record in rows] for name, rows in splits.items()}
    encoder = FeatureEncoder.fit(features["fit"], n_features=config.n_features)
    matrices = {name: encoder.transform(rows) for name, rows in features.items()}
    labels = {
        name: np.asarray([record.label for record in rows], dtype=np.int32)
        for name, rows in splits.items()
    }
    prevalence = float(labels["fit"].mean())
    trials = []

    run_trial = _trial_runner(budget, trials, progress_callback)

    linear, lr_loss, selected_c = _select_logistic(
        matrices["fit"],
        labels["fit"],
        matrices["tune"],
        labels["tune"],
        lr_cs,
        config.seed,
        run_trial,
        {"solver": "liblinear", "max_iter": 500},
    )

    fit_matrix = xgb.DMatrix(matrices["fit"], label=labels["fit"], nthread=config.threads)
    tune_matrix = xgb.DMatrix(matrices["tune"], label=labels["tune"], nthread=config.threads)
    booster, xgb_loss, selected_parameters = None, math.inf, None
    for index, overrides in enumerate(grid):
        parameters = {**_base_parameters(config), **overrides}

        def fit_booster(parameters=parameters):
            model = xgb.train(
                parameters,
                fit_matrix,
                num_boost_round=config.max_rounds,
                evals=[(tune_matrix, "tune")],
                early_stopping_rounds=config.early_stopping_rounds,
                verbose_eval=False,
                callbacks=[_BudgetCallback(budget)],
            )
            model = model[: model.best_iteration + 1]
            candidate = FittedModels(encoder, model, linear, 1.0, 0.0, prevalence, {})
            probabilities = candidate.to_bundle().predict_encoded(
                matrices["tune"], predictor="xgboost_raw"
            )
            loss = float(binary_log_losses(labels["tune"], probabilities).mean())
            return model, loss, {"boosting_rounds": model.num_boosted_rounds()}

        candidate, loss = run_trial("xgboost", index, parameters, fit_booster)
        if loss < xgb_loss:
            booster, xgb_loss, selected_parameters = candidate, loss, parameters

    budget.check()
    calibration_started = time.process_time()
    calibration_margins = booster.inplace_predict(matrices["calibrate"], predict_type="margin")
    calibrator = LogisticRegression(C=1e6, solver="lbfgs", max_iter=500, random_state=config.seed)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        calibrator.fit(calibration_margins.reshape(-1, 1), labels["calibrate"])
    budget.check()
    slope, intercept = float(calibrator.coef_[0, 0]), float(calibrator.intercept_[0])
    calibration_elapsed = time.process_time() - calibration_started
    report = {
        "format_version": 1,
        "training_config": asdict(config),
        "runtime": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("numpy", "scipy", "scikit-learn", "xgboost")},
        },
        "effective_parameters": {
            "xgboost": selected_parameters,
            "logistic_regression": linear.get_params(),
            "calibrator": calibrator.get_params(),
        },
        "source_files": {
            name: file_sha256(Path(__file__).with_name(name))
            for name in ("data.py", "features.py", "model.py", "training.py", "artifacts.py")
        },
        "development_trials": trials,
        "lr_tune_candidates": [
            {"C": row["parameters"]["C"], "log_loss": row["tune_log_loss"]}
            for row in trials
            if row["family"] == "logistic_regression"
        ],
        "xgboost_tune_candidates": [row for row in trials if row["family"] == "xgboost"],
        "selected_lr_C": selected_c,
        "fit_prevalence": prevalence,
        "selected_xgboost_parameters": selected_parameters,
        "boosting_rounds": booster.num_boosted_rounds(),
        "development_counts": {
            name: {"count": len(rows), "positive_count": int(labels[name].sum())}
            for name, rows in splits.items()
        },
        "cpu_seconds": budget.elapsed(),
        "cpu_budget_seconds": float(cpu_budget_seconds),
        "calibration": {
            "elapsed_cpu_seconds": calibration_elapsed,
            "parameters": calibrator.get_params(),
        },
        "limitations": [
            "point estimates only; no uncertainty intervals",
            "released-sample CTR, not population CTR",
            "not a serving-capacity benchmark",
        ],
    }
    budget.check()
    return FittedModels(encoder, booster, linear, slope, intercept, prevalence, report)


def export_bundle(fitted: FittedModels, output_dir: Path | str, report: dict) -> None:
    """Publish the shared native artifact format; no test data enters this function."""
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(f"experiment already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".bundle-", dir=output.parent) as temporary:
        staging = Path(temporary) / "content"
        staging.mkdir()
        (staging / "encoder.json").write_bytes(canonical_json(fitted.encoder.to_dict()))
        (staging / "calibrator.json").write_bytes(
            canonical_json({"slope": fitted.slope, "intercept": fitted.intercept})
        )
        (staging / "report.json").write_bytes(canonical_json(report))
        fitted.booster.save_model(staging / "xgboost.ubj")
        np.savez_compressed(
            staging / "linear.npz",
            coefficients=fitted.linear.coef_[0],
            intercept=fitted.linear.intercept_[0],
        )
        manifest = {
            "format_version": 1,
            "files": {name: file_sha256(staging / name) for name in ARTIFACT_FILES},
        }
        (staging / "manifest.json").write_bytes(canonical_json(manifest))
        staging.rename(output)


def train(
    splits: dict[str, list[Record]],
    data_manifest: dict,
    output_dir: Path | str,
    config: TrainingConfig = TrainingConfig(),
) -> dict:
    """Legacy four-role convenience entry point; selection remains development-only."""
    if Path(output_dir).exists():
        raise FileExistsError(f"experiment already exists: {output_dir}")
    validate_splits(splits)
    for name, rows in splits.items():
        if {record.label for record in rows} != {0, 1}:
            raise ValueError(f"{name} requires nonempty data with both label classes")
    fitted = fit_development(splits["fit"], splits["tune"], splits["calibrate"], config)
    bundle = fitted.to_bundle()
    rows = [record.features for record in splits["test"]]
    labels = np.asarray([record.label for record in splits["test"]], dtype=np.int32)
    predictions = {
        "constant": np.full(len(rows), fitted.fit_prevalence),
        **{
            name: bundle.predict(rows, predictor=name)
            for name in ("logistic_regression", "xgboost_raw", "xgboost")
        },
    }
    report = {
        **fitted.report,
        "data": data_manifest,
        "test_metrics": {name: evaluate(labels, values) for name, values in predictions.items()},
    }
    export_bundle(fitted, output_dir, report)
    return report
