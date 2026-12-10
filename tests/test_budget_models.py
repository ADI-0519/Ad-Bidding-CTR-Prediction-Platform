"""Genuine tiny boosters test budget selection; never research performance."""

from unittest.mock import patch

import numpy as np
import pytest
import xgboost as xgb

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.calibration import CalibrationMap
from ctr_platform.features import FeatureEncoder
from ctr_platform.model import export_budget_bundle, load_bundle, verify_budget_derivation
from ctr_platform.training import TrainingConfig, fit_budget_boosters, train
from tests.support import fixture_splits


@pytest.fixture
def encoded():
    records = fixture_splits(32)
    encoder = FeatureEncoder.fit([r.features for r in records["fit"]], n_features=128)
    matrices = {key: encoder.transform([r.features for r in rows]) for key, rows in records.items()}
    labels = {
        key: np.asarray([r.label for r in rows], dtype=np.int32) for key, rows in records.items()
    }
    return records, matrices, labels


def fit_small(encoded, **kwargs):
    _rows, x, y = encoded
    return fit_budget_boosters(
        x["fit"],
        y["fit"],
        x["tune"],
        y["tune"],
        TrainingConfig(n_features=128, max_rounds=8, seed=7),
        budgets=(1, 3, 5, 8),
        xgboost_grid=[
            {"max_depth": 2, "eta": 0.1, "min_child_weight": 0},
            {"max_depth": 3, "eta": 0.3, "min_child_weight": 0},
        ],
        **kwargs,
    )


def test_each_budget_selects_its_own_grid_winner_and_ties_keep_order(encoded):
    scores = [0.2, 0.4, 0.1, 0.3, 0.1, 0.4, 0.2, 0.1]
    with patch(
        "ctr_platform.training.binary_log_losses", side_effect=[np.array([s]) for s in scores]
    ):
        selected = fit_small(encoded)
    assert selected.selected_indices == {1: 1, 3: 0, 5: 0, 8: 1}
    assert len(selected.trajectories) == len(selected.trials) == 2
    assert [trial["budget_tune_log_loss"] for trial in selected.trials] == [
        {"1": 0.2, "3": 0.4, "5": 0.1, "8": 0.3},
        {"1": 0.1, "3": 0.4, "5": 0.2, "8": 0.1},
    ]


def test_full_paths_are_fresh_exact_round_fits_and_prefixes_match_standalone(encoded):
    _rows, x, y = encoded
    events = []
    with patch("ctr_platform.training.xgb.train", wraps=xgb.train) as fitting:
        selected = fit_small(encoded, progress_callback=events.append)
    assert fitting.call_count == len(events) == 2
    assert selected.budgets == (1, 3, 5, 8)
    for call, full, trial in zip(
        fitting.call_args_list, selected.trajectories, selected.trials, strict=True
    ):
        assert call.kwargs["num_boost_round"] == full.num_boosted_rounds() == 8
        assert call.kwargs.get("early_stopping_rounds") is None
        assert call.kwargs.get("xgb_model") is None
        assert trial["status"] == "completed"
        for rounds in (1, 3):
            independent = xgb.train(
                trial["parameters"],
                xgb.DMatrix(x["fit"], label=y["fit"], nthread=1),
                num_boost_round=rounds,
            )
            np.testing.assert_array_equal(
                independent.inplace_predict(x["tune"], predict_type="margin"),
                full[:rounds].inplace_predict(x["tune"], predict_type="margin"),
            )


def test_failed_last_grid_trial_never_returns_a_partial_winner(encoded):
    calls = 0
    original = xgb.train

    def fit(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("final trial failed")
        return original(*args, **kwargs)

    events = []
    with patch("ctr_platform.training.xgb.train", side_effect=fit):
        with pytest.raises(RuntimeError, match="final trial"):
            fit_small(encoded, progress_callback=events.append)
    assert [event["status"] for event in events] == ["completed", "failed"]


def test_encoded_contract_and_cpu_exhaustion_fail_before_training(encoded):
    _rows, x, y = encoded
    cases = [
        (x["fit"].toarray(), y["fit"], x["tune"], y["tune"]),
        (x["fit"], np.zeros_like(y["fit"]), x["tune"], y["tune"]),
        (x["fit"], y["fit"].astype(float), x["tune"], y["tune"]),
        (x["fit"], y["fit"], x["tune"][:, :-1], y["tune"]),
    ]
    with patch("ctr_platform.training.xgb.train", side_effect=AssertionError("training started")):
        for args in cases:
            with pytest.raises(ValueError):
                fit_budget_boosters(*args)
    with patch("ctr_platform.training.time.process_time", side_effect=range(100)):
        with pytest.raises(TimeoutError):
            fit_small(encoded, cpu_budget_seconds=0.5)


@pytest.mark.parametrize(
    "budgets", [(True, 8), (0, 8), (3, 1, 8), (1, 1, 8), (1, 9), (), (1, 2, 3)]
)
def test_invalid_budgets_fail_before_training(encoded, budgets):
    _rows, x, y = encoded
    with patch("ctr_platform.training.xgb.train", side_effect=AssertionError("training started")):
        with pytest.raises(ValueError):
            fit_budget_boosters(
                x["fit"],
                y["fit"],
                x["tune"],
                y["tune"],
                TrainingConfig(n_features=128, max_rounds=8),
                budgets=budgets,
            )


def test_exported_budget_is_real_native_slice_not_old_parent(encoded, tmp_path):
    rows, x, _y = encoded
    parent_path = tmp_path / "reference"
    train(rows, {}, parent_path, TrainingConfig(n_features=128, max_rounds=4))
    reference = load_bundle(parent_path)
    selected = fit_small(encoded)
    trajectory = selected.trajectories[1]
    source = tmp_path / "trajectory.ubj"
    trajectory.save_model(source)
    before = {p.name: file_sha256(p) for p in parent_path.iterdir()}
    linear_hashes = set()
    for mapping in (CalibrationMap("raw"), CalibrationMap("sigmoid", (0.8, -0.1))):
        output = tmp_path / mapping.method
        export_budget_bundle(
            parent_path,
            trajectory,
            3,
            mapping,
            reference.coefficients,
            reference.intercept,
            output,
            {
                "lr_selection_sha256": "a" * 64,
                "training_trial_sha256": "b" * 64,
                "training_trial_id": "xgboost-0001",
            },
        )
        bundle = load_bundle(output)
        proof = verify_budget_derivation(parent_path, output, source, "b" * 64)
        assert proof["round_budget"] == bundle.booster.num_boosted_rounds() == 3
        assert proof["derivation"] == "budget_selected_trajectory"
        assert proof["reference_role"] == "encoder_only"
        np.testing.assert_allclose(
            bundle.predict_encoded(x["tune"]),
            mapping.predict(trajectory[:3].inplace_predict(x["tune"], predict_type="margin")),
            atol=1e-7,
            rtol=0,
        )
        linear_hashes.add(file_sha256(output / "linear.npz"))
    assert len(linear_hashes) == 1
    assert before == {p.name: file_sha256(p) for p in parent_path.iterdir()}


def test_budget_verifier_rejects_loader_time_manifest_rebinding(encoded, tmp_path):
    import json

    import ctr_platform.model as artifact_model

    rows, _x, _y = encoded
    reference_path = tmp_path / "reference"
    train(rows, {}, reference_path, TrainingConfig(n_features=128, max_rounds=4))
    reference = load_bundle(reference_path)
    full = fit_small(encoded).trajectories[0]
    trajectory_path = tmp_path / "full.ubj"
    full.save_model(trajectory_path)
    output = tmp_path / "budget"
    export_budget_bundle(
        reference_path,
        full,
        3,
        CalibrationMap("raw"),
        reference.coefficients,
        reference.intercept,
        output,
        {
            "lr_selection_sha256": "a" * 64,
            "training_trial_sha256": "b" * 64,
            "training_trial_id": "xgboost-0000",
        },
    )
    original = artifact_model.load_bundle

    def load_then_edit(path):
        result = original(path)
        if Path(path) == output:
            manifest = json.loads((output / "manifest.json").read_bytes())
            manifest["unexpected"] = "changed during loading"
            (output / "manifest.json").write_bytes(canonical_json(manifest))
        return result

    from pathlib import Path

    with patch("ctr_platform.model.load_bundle", side_effect=load_then_edit):
        with pytest.raises(ValueError, match="artifact bytes"):
            verify_budget_derivation(reference_path, output, trajectory_path, "b" * 64)
