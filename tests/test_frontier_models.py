"""Actual tiny models exercise prefix/LR contracts, never frontier evidence."""

import json
import shutil
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from sklearn.exceptions import ConvergenceWarning

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.calibration import CalibrationMap
from ctr_platform.features import FeatureEncoder
from ctr_platform.model import export_prefix_bundle, load_bundle, verify_prefix_derivation
from ctr_platform.training import (
    LR_FIT_SETTINGS,
    TrainingConfig,
    fit_development,
    fit_logistic_baseline,
    train,
)
from tests.support import fixture_splits


@pytest.fixture
def encoded_roles():
    rows = fixture_splits(32)
    encoder = FeatureEncoder.fit([r.features for r in rows["fit"]], n_features=128)
    matrices = {
        role: encoder.transform([r.features for r in values]) for role, values in rows.items()
    }
    labels = {
        role: np.asarray([r.label for r in values], dtype=np.int32) for role, values in rows.items()
    }
    return rows, matrices, labels


def test_new_lr_grid_uses_shared_trials_and_returns_frozen_numeric_parameters(encoded_roles):
    _rows, x, y = encoded_roles
    events = []
    coefficients, intercept, strength, trials = fit_logistic_baseline(
        x["fit"], y["fit"], x["tune"], y["tune"], progress_callback=events.append
    )
    assert len(trials) == len(events) == 5
    assert [r["parameters"]["C"] for r in trials] == [0.001, 0.01, 0.1, 1, 10]
    assert all(r["status"] == "completed" and r["family"] == "logistic_regression" for r in trials)
    expected = min(trials, key=lambda r: r["tune_log_loss"])
    assert strength == expected["parameters"]["C"]
    assert coefficients.shape == (128,) and coefficients.dtype == np.float64
    assert not coefficients.flags.writeable and np.isfinite(intercept)
    for name, value in dict(LR_FIT_SETTINGS).items():
        assert expected["parameters"][name] == value


def test_legacy_lr_selection_matches_public_trainer_with_legacy_settings(encoded_roles):
    rows, _x, _y = encoded_roles
    fitted = fit_development(
        rows["fit"],
        rows["tune"],
        rows["calibrate"],
        TrainingConfig(n_features=128, max_rounds=4, seed=7),
    )
    trial = fitted.report["development_trials"][0]
    assert trial["parameters"] == {
        "C": 0.1,
        "solver": "liblinear",
        "max_iter": 500,
        "random_state": 7,
    }
    assert len(fitted.report["lr_tune_candidates"]) == 3
    # Independently reproduce the legacy constructor rather than comparing two
    # refactored call sites that could share the same regression.
    from sklearn.linear_model import LogisticRegression

    matrix = fitted.encoder.transform([r.features for r in rows["fit"]])
    labels = np.asarray([r.label for r in rows["fit"]], dtype=np.int32)
    reference = LogisticRegression(
        C=fitted.report["selected_lr_C"], solver="liblinear", max_iter=500, random_state=7
    ).fit(matrix, labels)
    np.testing.assert_array_equal(fitted.linear.coef_, reference.coef_)
    np.testing.assert_array_equal(fitted.linear.intercept_, reference.intercept_)


def test_lr_ties_keep_first_declared_c_and_no_failed_grid_returns_winner(encoded_roles):
    _rows, x, y = encoded_roles
    with patch("ctr_platform.training.binary_log_losses", return_value=np.ones(len(y["tune"]))):
        _coef, _intercept, selected, trials = fit_logistic_baseline(
            x["fit"], y["fit"], x["tune"], y["tune"], cs=(10, 0.001)
        )
    assert selected == 10 and len(trials) == 2
    events = []
    with patch(
        "ctr_platform.training.LogisticRegression.fit", side_effect=ConvergenceWarning("injected")
    ):
        with pytest.raises(ConvergenceWarning):
            fit_logistic_baseline(
                x["fit"], y["fit"], x["tune"], y["tune"], progress_callback=events.append
            )
    assert len(events) == 1 and events[0]["status"] == "failed"
    with patch("ctr_platform.training.time.process_time", side_effect=range(20)):
        with pytest.raises(TimeoutError):
            fit_logistic_baseline(x["fit"], y["fit"], x["tune"], y["tune"], cpu_budget_seconds=0.5)


@pytest.mark.parametrize("bad", [True, 0, np.nan, -1])
def test_bad_lr_cs_reject_before_training(encoded_roles, bad):
    _rows, x, y = encoded_roles
    with patch(
        "ctr_platform.training.LogisticRegression", side_effect=AssertionError("fit started")
    ):
        with pytest.raises(ValueError):
            fit_logistic_baseline(x["fit"], y["fit"], x["tune"], y["tune"], cs=(bad,))


def test_lr_encoded_and_label_contracts_fail_before_training(encoded_roles):
    _rows, x, y = encoded_roles
    bad = [
        (x["fit"].toarray(), y["fit"], x["tune"], y["tune"]),
        (x["fit"], np.zeros_like(y["fit"]), x["tune"], y["tune"]),
        (x["fit"], y["fit"].astype(float), x["tune"], y["tune"]),
        (x["fit"], y["fit"], x["tune"][:, :-1], y["tune"]),
        (x["fit"], np.ma.array(y["fit"], mask=True), x["tune"], y["tune"]),
    ]
    for args in bad:
        with patch(
            "ctr_platform.training.LogisticRegression", side_effect=AssertionError("fit started")
        ):
            with pytest.raises(ValueError):
                fit_logistic_baseline(*args)


@pytest.fixture(scope="module")
def prefix_parent(tmp_path_factory):
    root = tmp_path_factory.mktemp("prefix-parent")
    path = root / "base"
    rows = fixture_splits(32)
    train(rows, {}, path, TrainingConfig(n_features=128, max_rounds=8, early_stopping_rounds=8))
    return path, rows


def test_prefix_artifacts_really_slice_native_tree_and_share_new_linear_bytes(
    prefix_parent, tmp_path
):
    parent_path, rows = prefix_parent
    parent = load_bundle(parent_path)
    old = {p.name: file_sha256(p) for p in parent_path.iterdir()}
    matrix = parent.encoder.transform([r.features for r in rows["test"]])
    coefficients = parent.coefficients + 0.01
    outputs = []
    total = parent.booster.num_boosted_rounds()
    for rounds in (1, total):
        for mapping in (CalibrationMap("raw"), CalibrationMap("sigmoid", (0.8, -0.1))):
            output = tmp_path / f"n{rounds}-{mapping.method}"
            manifest = export_prefix_bundle(
                parent_path,
                rounds,
                mapping,
                coefficients,
                0.25,
                output,
                {"lr_selection_sha256": "a" * 64},
            )
            assert manifest["format_version"] == 2
            deployed = load_bundle(output)
            expected = (
                parent.booster[:rounds]
                .inplace_predict(matrix, predict_type="margin")
                .astype(np.float64)
            )
            np.testing.assert_array_equal(deployed.predict_margins_encoded(matrix), expected)
            np.testing.assert_array_equal(
                deployed.predict_encoded(matrix), mapping.predict(expected)
            )
            np.testing.assert_array_equal(deployed.coefficients, coefficients)
            assert deployed.intercept == 0.25
            proof = verify_prefix_derivation(parent_path, output)
            assert proof["prefix_rounds"] == rounds and proof["parent_rounds"] == total
            assert proof["method"] == mapping.method and proof["lr_selection_sha256"] == "a" * 64
            assert proof["parent_tree_sha256"] == old["xgboost.ubj"]
            outputs.append(output)
            with pytest.raises(FileExistsError):
                export_prefix_bundle(
                    parent_path,
                    rounds,
                    mapping,
                    coefficients,
                    0.25,
                    output,
                    {"lr_selection_sha256": "a" * 64},
                )
    assert len({file_sha256(p / "linear.npz") for p in outputs}) == 1
    import zipfile

    with zipfile.ZipFile(outputs[0] / "linear.npz") as archive:
        assert all(entry.date_time == (1980, 1, 1, 0, 0, 0) for entry in archive.infolist())
    assert file_sha256(outputs[0] / "linear.npz") != old["linear.npz"]
    assert {p.name: file_sha256(p) for p in parent_path.iterdir()} == old


@pytest.mark.parametrize("rounds", [False, 0, -1, 10000, 1.5])
def test_invalid_prefix_rounds_never_publish(prefix_parent, tmp_path, rounds):
    base, _rows = prefix_parent
    parent = load_bundle(base)
    output = tmp_path / "bad"
    with pytest.raises(ValueError):
        export_prefix_bundle(
            base,
            rounds,
            CalibrationMap("raw"),
            parent.coefficients,
            0.0,
            output,
            {"lr_selection_sha256": "a" * 64},
        )
    assert not output.exists()


def test_invalid_linear_or_map_and_missing_lineage_never_publish(prefix_parent, tmp_path):
    base, _rows = prefix_parent
    parent = load_bundle(base)
    for index, (mapping, coef, intercept, report) in enumerate(
        [
            (
                CalibrationMap("raw"),
                parent.coefficients[:-1],
                0.0,
                {"lr_selection_sha256": "a" * 64},
            ),
            (CalibrationMap("raw"), np.full(128, np.nan), 0.0, {"lr_selection_sha256": "a" * 64}),
            (CalibrationMap("raw"), parent.coefficients, True, {"lr_selection_sha256": "a" * 64}),
            (
                CalibrationMap("raw"),
                np.ma.array(parent.coefficients, mask=True),
                0.0,
                {"lr_selection_sha256": "a" * 64},
            ),
            (
                CalibrationMap("beta", (1, 1, 0)),
                parent.coefficients,
                0.0,
                {"lr_selection_sha256": "a" * 64},
            ),
            (CalibrationMap("raw"), parent.coefficients, 0.0, {}),
        ]
    ):
        output = tmp_path / str(index)
        with pytest.raises((TypeError, ValueError)):
            export_prefix_bundle(base, 1, mapping, coef, intercept, output, report)
        assert not output.exists()


def test_checksum_consistent_false_prefix_metadata_is_rejected(prefix_parent, tmp_path):
    base, _rows = prefix_parent
    parent = load_bundle(base)
    output = tmp_path / "prefix"
    export_prefix_bundle(
        base,
        1,
        CalibrationMap("raw"),
        parent.coefficients,
        0.0,
        output,
        {"lr_selection_sha256": "a" * 64},
    )
    report = json.loads((output / "report.json").read_bytes())
    report["prefix_rounds"] = parent.booster.num_boosted_rounds()
    (output / "report.json").write_bytes(canonical_json(report))
    manifest = json.loads((output / "manifest.json").read_bytes())
    manifest["files"]["report.json"] = file_sha256(output / "report.json")
    (output / "manifest.json").write_bytes(canonical_json(manifest))
    with pytest.raises(ValueError, match="prefix"):
        verify_prefix_derivation(base, output)


def test_prefix_corruption_or_parent_change_before_publication_has_no_output(
    prefix_parent, tmp_path
):
    import xgboost as xgb

    from ctr_platform import model

    source, _rows = prefix_parent
    base = tmp_path / "private-parent"
    shutil.copytree(source, base)
    parent = load_bundle(base)
    save = xgb.Booster.save_model

    def corrupt(booster, path):
        save(booster, path)
        Path(path).write_bytes(Path(path).read_bytes() + b"broken")

    with (
        patch.object(xgb.Booster, "save_model", new=corrupt),
        pytest.raises(ValueError, match="prefix"),
    ):
        export_prefix_bundle(
            base,
            1,
            CalibrationMap("raw"),
            parent.coefficients,
            0.0,
            tmp_path / "broken",
            {"lr_selection_sha256": "a" * 64},
        )
    assert not (tmp_path / "broken").exists()

    load = model.load_bundle

    def change_after_staged_validation(path):
        result = load(path)
        if Path(path) != base:
            report = base / "report.json"
            report.write_bytes(report.read_bytes() + b" ")
        return result

    with (
        patch.object(model, "load_bundle", side_effect=change_after_staged_validation),
        pytest.raises(ValueError, match="base artifacts"),
    ):
        export_prefix_bundle(
            base,
            1,
            CalibrationMap("raw"),
            parent.coefficients,
            0.0,
            tmp_path / "changed",
            {"lr_selection_sha256": "a" * 64},
        )
    assert not (tmp_path / "changed").exists()
