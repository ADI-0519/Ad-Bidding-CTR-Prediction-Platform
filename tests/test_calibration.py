"""Synthetic calibration contracts; not prediction-quality study evidence."""

import json
from dataclasses import FrozenInstanceError
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from scipy.optimize import minimize
from scipy.special import expit
from sklearn.isotonic import IsotonicRegression

from ctr_platform.calibration import FIT_SETTINGS, CalibrationMap, fit_calibrator


@pytest.fixture
def distorted_sample():
    margins = np.repeat([-3.0, -1.0, 0.0, 1.0, 3.0], 100)
    labels = np.concatenate(
        [np.r_[np.ones(n, dtype=int), np.zeros(100 - n, dtype=int)] for n in (2, 10, 30, 70, 95)]
    )
    return margins, labels


@pytest.mark.parametrize(
    "method,parameters", [("raw", ()), ("sigmoid", (1, 0)), ("beta", (1, 1, 0))]
)
def test_identity_extreme_finite_margins_and_single_batch_parity(method, parameters):
    values = np.array([-1000.0, -100.0, -1.0, 0.0, 1.0, 100.0, 1000.0])
    mapping = CalibrationMap(method, parameters)
    actual = mapping.predict(values)
    assert actual.dtype == np.float64
    np.testing.assert_allclose(actual, expit(values), atol=1e-15, rtol=1e-15)
    np.testing.assert_array_equal(actual, [mapping.predict([value])[0] for value in values])
    assert np.isfinite(actual).all() and ((actual >= 0) & (actual <= 1)).all()


def test_calibrator_and_serialization_do_not_alias_mutable_inputs():
    parameters = [1.2, -0.3]
    mapping = CalibrationMap("sigmoid", parameters)
    parameters[0] = 9
    assert mapping.parameters == (1.2, -0.3)
    with pytest.raises(FrozenInstanceError):
        mapping.method = "raw"
    exported = mapping.to_dict()
    restored = CalibrationMap.from_dict(json.loads(json.dumps(exported, allow_nan=False)))
    assert restored == mapping
    exported["parameters"][0] = 8
    assert mapping.parameters == (1.2, -0.3)


def test_finite_parameters_do_not_silently_saturate_overflowed_cancellation():
    # Equal beta coefficients reduce its exact logit to a*m+c, here zero.
    mapping = CalibrationMap("beta", (1.7e308, 1.7e308, -1.7e308))
    with pytest.raises(ValueError, match="arithmetic"):
        mapping.predict([1.0])
    with pytest.raises(ValueError, match="arithmetic"):
        CalibrationMap("sigmoid", (1.7e308, 0)).predict([2.0])


def test_isotonic_constructor_and_export_copy_threshold_arrays():
    x, y = [0.1, 0.9], [0.2, 0.8]
    mapping = CalibrationMap("isotonic", (), x, y)
    x[0], y[0] = 0.5, 0.6
    exported = mapping.to_dict()
    exported["x_thresholds"][0] = 0.4
    exported["y_thresholds"][0] = 0.7
    assert mapping.x_thresholds == (0.1, 0.9)
    assert mapping.y_thresholds == (0.2, 0.8)


def test_fixed_settings_cannot_be_mutated_and_can_be_serialized():
    with pytest.raises(TypeError):
        FIT_SETTINGS["maxiter"] = 1
    assert json.loads(json.dumps(dict(FIT_SETTINGS)))["maxiter"] == 1000


@pytest.mark.parametrize(
    "method,parameters,x,y",
    [
        ("unknown", (), (), ()),
        ("raw", (1,), (), ()),
        ("sigmoid", (0, 0), (), ()),
        ("sigmoid", (-1, 0), (), ()),
        ("sigmoid", (True, 0), (), ()),
        ("sigmoid", (1, np.nan), (), ()),
        ("beta", (-1, 1, 0), (), ()),
        ("beta", (1, 1), (), ()),
        ("beta", (1, 1, 0), (0,), (0,)),
        ("isotonic", (), (), ()),
        ("isotonic", (), (0, 0), (0, 1)),
        ("isotonic", (), (0, 1), (1, 0)),
        ("isotonic", (), (-0.1, 1), (0, 1)),
        ("isotonic", (), (0, 1), (0, 1.1)),
        ("isotonic", (), (0, 1), (0,)),
    ],
)
def test_invalid_map_parameters_fail_closed(method, parameters, x, y):
    with pytest.raises(ValueError):
        CalibrationMap(method, parameters, x, y)


@pytest.mark.parametrize(
    "values",
    [
        [],
        [True, 0],
        ["0", "1"],
        [np.nan],
        [np.inf],
        [[0]],
        [1j],
        np.ma.array([0, 1], mask=[True, False]),
    ],
)
def test_invalid_margin_inputs_rejected(values):
    with pytest.raises(ValueError):
        CalibrationMap("raw").predict(values)


def test_serialized_schema_is_exact_and_version_is_not_boolean():
    original = CalibrationMap("beta", (1, 1, 0)).to_dict()
    assert set(original) == {
        "format_version",
        "method",
        "parameters",
        "x_thresholds",
        "y_thresholds",
    }
    for change in (
        {"format_version": True},
        {"format_version": 2},
        {"extra": 0},
        {"parameters": "1,1,0"},
    ):
        with pytest.raises(ValueError):
            CalibrationMap.from_dict({**original, **change})
    with pytest.raises(ValueError):
        CalibrationMap.from_dict({key: value for key, value in original.items() if key != "method"})


def test_isotonic_export_matches_reference_ties_interpolation_and_endpoints():
    margins = np.array([-3, -3, -1, 0, 1, 1, 2, 3], dtype=float)
    labels = np.array([0, 1, 0, 0, 1, 0, 1, 1])
    mapping = fit_calibrator("isotonic", margins, labels)
    reference = IsotonicRegression(y_min=0, y_max=1, increasing=True, out_of_bounds="clip").fit(
        expit(margins), labels
    )
    query = np.r_[np.linspace(-5, 5, 101), -1000, 1000]
    np.testing.assert_array_equal(mapping.predict(query), reference.predict(expit(query)))
    np.testing.assert_array_equal(
        CalibrationMap.from_dict(mapping.to_dict()).predict(query), mapping.predict(query)
    )
    assert np.all(np.diff(mapping.predict(np.sort(query))) >= 0)
    constant = fit_calibrator("isotonic", np.zeros(4), np.array([0, 0, 0, 1]))
    np.testing.assert_array_equal(constant.predict([-1000, 0, 1000]), [0.25, 0.25, 0.25])


@pytest.mark.parametrize("method", ["sigmoid", "beta"])
def test_parametric_fit_analytic_gradient_and_fixed_solver_contract(method, distorted_sample):
    margins, labels = distorted_sample

    def inspect(fun, x0, **kwargs):
        assert kwargs["method"] == "L-BFGS-B" and kwargs["jac"] is True
        if method == "sigmoid":
            np.testing.assert_array_equal(x0, [1, 0])
            assert kwargs["bounds"] == ((1e-8, None), (None, None))
        else:
            np.testing.assert_array_equal(x0, [1, 1, 0])
            assert kwargs["bounds"] == ((0, None), (0, None), (None, None))
        assert kwargs["options"] == {
            name: FIT_SETTINGS[name]
            for name in ("maxiter", "maxfun", "maxcor", "ftol", "gtol", "maxls")
        }
        point = np.array([1.2, -0.3] if method == "sigmoid" else [0.8, 1.1, -0.3])
        loss, gradient = fun(point)
        step = 1e-5
        numeric = np.array(
            [
                (
                    fun(point + np.eye(len(point))[i] * step)[0]
                    - fun(point - np.eye(len(point))[i] * step)[0]
                )
                / (2 * step)
                for i in range(len(point))
            ]
        )
        assert np.isfinite(loss)
        np.testing.assert_allclose(gradient, numeric, atol=1e-8, rtol=1e-6)
        return minimize(fun, x0, **kwargs)

    with patch("ctr_platform.calibration.minimize", side_effect=inspect) as optimize:
        mapping = fit_calibrator(method, margins, labels)
    optimize.assert_called_once()
    values = mapping.predict(margins)

    def loss(p):
        return -np.mean(labels * np.log(p) + (1 - labels) * np.log1p(-p))

    assert loss(values) < loss(expit(margins))
    assert np.all(np.diff(mapping.predict(np.linspace(-10, 10, 100))) >= 0)


@pytest.mark.parametrize(
    "labels", [[0, 0], [1, 1], [False, 1], [0.0, 1.0], [0, 2], [[0], [1]], [0]]
)
def test_bad_fit_labels_fail_before_optimizer(labels):
    with patch("ctr_platform.calibration.minimize", side_effect=AssertionError("optimizer used")):
        with pytest.raises(ValueError):
            fit_calibrator("sigmoid", [-1, 1], labels)


def test_raw_is_not_an_extra_fitting_attempt():
    with pytest.raises(ValueError, match="raw"):
        fit_calibrator("raw", [-1, 1], [0, 1])


def test_nonrepresentable_objective_aborts_without_partial_map():
    with pytest.raises(RuntimeError, match="nonfinite calibration"):
        fit_calibrator("sigmoid", [-1e308, 1e308], [1, 0])


@pytest.mark.parametrize(
    "result",
    [
        SimpleNamespace(success=False, message="iteration budget", x=np.array([1.0, 0]), fun=0.5),
        SimpleNamespace(success=True, message="bad", x=np.array([np.nan, 0]), fun=0.5),
        SimpleNamespace(success=True, message="bad", x=np.array([1.0, 0]), fun=np.nan),
    ],
)
def test_failed_or_nonfinite_solver_never_returns_partial_fit(result):
    with patch("ctr_platform.calibration.minimize", return_value=result):
        with pytest.raises(RuntimeError):
            fit_calibrator("sigmoid", [-1, 1], [0, 1])
