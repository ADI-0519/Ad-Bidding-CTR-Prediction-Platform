"""Immutable numeric margin-to-probability maps and fixed calibration-only fits."""

from dataclasses import dataclass
from types import MappingProxyType

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
from sklearn.isotonic import IsotonicRegression

METHODS = ("raw", "sigmoid", "beta", "isotonic")
MAX_KNOTS = 200_000
FIT_SETTINGS = MappingProxyType(
    {
        "optimizer": "L-BFGS-B",
        "loss": "unpenalized_mean_binary_log_loss",
        "maxiter": 1000,
        "maxfun": 15000,
        "maxcor": 10,
        "maxls": 50,
        "ftol": 1e-12,
        "gtol": 1e-8,
        "sigmoid_min_slope": 1e-8,
        "beta_min_coefficient": 0.0,
        "isotonic_increasing": True,
        "isotonic_out_of_bounds": "clip",
        "isotonic_y_min": 0.0,
        "isotonic_y_max": 1.0,
    }
)


def _vector(values, name: str, *, allow_empty=False, integers=False) -> np.ndarray:
    if np.ma.isMaskedArray(values):
        raise ValueError(f"{name} cannot contain masked values")
    if isinstance(values, (list, tuple)) and any(
        isinstance(value, (bool, np.bool_)) for value in values
    ):
        raise ValueError(f"{name} cannot contain booleans")
    array = np.asarray(values)
    kinds = "iu" if integers else "iuf"
    if array.ndim != 1 or (not allow_empty and not array.size) or array.dtype.kind not in kinds:
        raise ValueError(f"{name} must be a finite {'integer ' if integers else ''}1D vector")
    with np.errstate(over="ignore", invalid="ignore"):
        converted = array.astype(np.float64, copy=False)
    if not np.isfinite(converted).all():
        raise ValueError(f"{name} must be representable as finite float64 values")
    return converted


def _numbers(values, name: str) -> tuple[float, ...]:
    return tuple(float(value) for value in _vector(values, name, allow_empty=True))


@dataclass(frozen=True)
class CalibrationMap:
    method: str
    parameters: tuple[float, ...] = ()
    x_thresholds: tuple[float, ...] = ()
    y_thresholds: tuple[float, ...] = ()

    def __post_init__(self):
        if not isinstance(self.method, str) or self.method not in METHODS:
            raise ValueError("unsupported calibration method")
        for name in ("parameters", "x_thresholds", "y_thresholds"):
            object.__setattr__(self, name, _numbers(getattr(self, name), name))
        sizes = {"raw": 0, "sigmoid": 2, "beta": 3, "isotonic": 0}
        if len(self.parameters) != sizes[self.method]:
            raise ValueError("wrong number of calibration parameters")
        if self.method == "sigmoid" and self.parameters[0] < FIT_SETTINGS["sigmoid_min_slope"]:
            raise ValueError("sigmoid slope must be at least 1e-8")
        if self.method == "beta" and min(self.parameters[:2]) < 0:
            raise ValueError("beta coefficients must be nonnegative")
        if self.method == "isotonic":
            x, y = self.x_thresholds, self.y_thresholds
            if (
                not 1 <= len(x) <= MAX_KNOTS
                or len(x) != len(y)
                or any(not 0 <= value <= 1 for values in (x, y) for value in values)
                or any(left >= right for left, right in zip(x[:-1], x[1:], strict=True))
                or any(left > right for left, right in zip(y[:-1], y[1:], strict=True))
            ):
                raise ValueError("invalid isotonic probability thresholds")
        elif self.x_thresholds or self.y_thresholds:
            raise ValueError("thresholds are only supported by isotonic calibration")

    def predict(self, margins) -> np.ndarray:
        values = _vector(margins, "margins")
        # An overflowing product can hide cancellation, so never silently
        # interpret an unrepresentable intermediate as a saturated probability.
        try:
            with np.errstate(over="raise", invalid="raise"):
                if self.method == "isotonic":
                    probabilities = np.interp(expit(values), self.x_thresholds, self.y_thresholds)
                else:
                    if self.method == "sigmoid":
                        values = self.parameters[0] * values + self.parameters[1]
                    elif self.method == "beta":
                        a, b, c = self.parameters
                        values = -a * np.logaddexp(0, -values) + b * np.logaddexp(0, values) + c
                    probabilities = expit(values)
        except FloatingPointError as error:
            raise ValueError("calibration arithmetic is not representable") from error
        result = np.asarray(probabilities, dtype=np.float64)
        if result.shape != values.shape or not np.isfinite(result).all():
            raise ValueError("calibration produced invalid probabilities")
        return result

    def to_dict(self) -> dict:
        return {
            "format_version": 1,
            "method": self.method,
            "parameters": list(self.parameters),
            "x_thresholds": list(self.x_thresholds),
            "y_thresholds": list(self.y_thresholds),
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "CalibrationMap":
        keys = {"format_version", "method", "parameters", "x_thresholds", "y_thresholds"}
        if (
            not isinstance(payload, dict)
            or set(payload) != keys
            or type(payload["format_version"]) is not int
            or payload["format_version"] != 1
            or any(type(payload[name]) is not list for name in keys - {"format_version", "method"})
        ):
            raise ValueError("unsupported or incomplete calibration map")
        return cls(**{name: payload[name] for name in keys - {"format_version"}})


def fit_calibrator(method: str, margins, labels) -> CalibrationMap:
    """One fixed fit; callers own disjoint data roles and cumulative CPU budget."""
    if not isinstance(method, str) or method not in METHODS or method == "raw":
        raise ValueError("fit method must be sigmoid, beta or isotonic; raw has no fit")
    values = _vector(margins, "margins")
    targets = _vector(labels, "labels", integers=True)
    if (
        targets.shape != values.shape
        or not np.isin(targets, [0, 1]).all()
        or len(np.unique(targets)) != 2
    ):
        raise ValueError("fitting requires matching binary integer labels with both classes")
    if method == "isotonic":
        fitted = IsotonicRegression(y_min=0, y_max=1, increasing=True, out_of_bounds="clip")
        fitted.fit(expit(values), targets)
        return CalibrationMap("isotonic", (), fitted.X_thresholds_, fitted.y_thresholds_)

    if method == "sigmoid":
        design = np.column_stack((values, np.ones(len(values))))
        initial, bounds = (1.0, 0.0), ((FIT_SETTINGS["sigmoid_min_slope"], None), (None, None))
    else:
        design = np.column_stack(
            (-np.logaddexp(0, -values), np.logaddexp(0, values), np.ones(len(values)))
        )
        initial, bounds = (1.0, 1.0, 0.0), ((0, None), (0, None), (None, None))

    def objective(parameters):
        with np.errstate(over="ignore", invalid="ignore"):
            logits = design @ parameters
            loss = float(np.mean(np.logaddexp(0, logits) - targets * logits))
            gradient = design.T @ (expit(logits) - targets) / len(targets)
        if not np.isfinite(loss) or not np.isfinite(gradient).all():
            raise RuntimeError("nonfinite calibration objective or gradient")
        return loss, gradient

    result = minimize(
        objective,
        np.asarray(initial),
        method="L-BFGS-B",
        jac=True,
        bounds=bounds,
        options={
            name: FIT_SETTINGS[name]
            for name in ("maxiter", "maxfun", "maxcor", "maxls", "ftol", "gtol")
        },
    )
    if not result.success or not np.isfinite(result.fun):
        raise RuntimeError(f"calibration optimizer did not converge: {result.message}")
    try:
        return CalibrationMap(method, result.x)
    except (TypeError, ValueError) as error:
        raise RuntimeError("calibration optimizer returned invalid parameters") from error
