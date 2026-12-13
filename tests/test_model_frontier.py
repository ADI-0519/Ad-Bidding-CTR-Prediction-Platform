"""Tiny real prefix models and guarded one-shot data access; not research results."""

import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.model import load_bundle
from ctr_platform.model_frontier import confirm_frontier, fit_frontier
from tests.study_support import sealed_frontier_input  # noqa: F401 -- registers shared fixture


@pytest.fixture(autouse=True)
def controlled_runtime(monkeypatch):
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        monkeypatch.setenv(name, "1")
    monkeypatch.setattr(
        "ctr_platform.model_frontier._source_snapshot", lambda: {"fixture": "frozen"}
    )


def test_actual_prefix_study_does_not_train_trees_or_open_holdout(
    frontier_input, tmp_path, monkeypatch
):
    protocol, prepared, parent, final = frontier_input
    opened = Path.open

    def guard(path, *args, **kwargs):
        if path in (final, prepared / "test.jsonl"):
            pytest.fail("development opened holdout")
        return opened(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "open", guard)
        with patch("xgboost.train", side_effect=AssertionError("new trees trained")):
            fit = fit_frontier(protocol, prepared, parent, tmp_path / "fitted")
    assert len(fit["lr_trials"]) == 5
    assert len(fit["calibration_trials"]) == 4
    assert len(fit["candidates"]) == 9
    assert (tmp_path / "fitted/fit-complete.json").exists()
    trees = []
    linears = set()
    for name in fit["candidate_order"][:-1]:
        bundle = tmp_path / "fitted" / fit["candidates"][name]["path"]
        trees.append(load_bundle(bundle).booster.num_boosted_rounds())
        linears.add(file_sha256(bundle / "linear.npz"))
    assert trees == [25, 25, 100, 100, 200, 200, 400, 400]
    assert len(linears) == 1


def test_claim_precedes_confirmation_callback_and_blocks_retry(frontier_input, tmp_path):
    protocol, prepared, parent, final = frontier_input
    fitted = tmp_path / "fitted"
    fit_frontier(protocol, prepared, parent, fitted)

    def acquire():
        assert (fitted / "confirmation-claim.json").exists()
        return final

    report = confirm_frontier(protocol, None, fitted, tmp_path / "evaluated", acquire_data=acquire)
    assert report["baseline"] == "prefix400_sigmoid"
    assert report["support"]["count"] == 48
    assert len(report["pooled"]) == 9
    assert report["primary_comparison"]["candidate"] == "prefix100_sigmoid"
    with pytest.raises(FileExistsError):
        confirm_frontier(protocol, final, fitted, tmp_path / "retry")


def test_missing_tree_blocks_before_acquisition(frontier_input, tmp_path):
    protocol, prepared, parent, _final = frontier_input
    fitted = tmp_path / "fitted"
    fit_frontier(protocol, prepared, parent, fitted)
    (fitted / "bundles/prefix025_raw/xgboost.ubj").unlink()
    with pytest.raises(ValueError, match="inventory|artifact"):
        confirm_frontier(
            protocol,
            None,
            fitted,
            tmp_path / "evaluated",
            acquire_data=lambda: pytest.fail("acquired"),
        )
    assert not (fitted / "confirmation-claim.json").exists()


def test_failed_acquisition_consumes_claim(frontier_input, tmp_path):
    protocol, prepared, parent, final = frontier_input
    fitted = tmp_path / "fitted"
    fit_frontier(protocol, prepared, parent, fitted)

    def fail():
        raise OSError("fixture acquisition failure")

    with pytest.raises(OSError):
        confirm_frontier(protocol, None, fitted, tmp_path / "failed", acquire_data=fail)
    assert (fitted / "confirmation-claim.json").exists()
    with pytest.raises(FileExistsError):
        confirm_frontier(protocol, final, fitted, tmp_path / "retry")


def reseal_candidate(fitted, name):
    """Adversarial fixture: content hashes alone must not override semantics."""
    from hashlib import sha256

    from ctr_platform.model import ARTIFACT_FILES

    path = fitted / "bundles" / name
    manifest = json.loads((path / "manifest.json").read_bytes())
    for filename in ARTIFACT_FILES:
        manifest["files"][filename] = file_sha256(path / filename)
    (path / "manifest.json").write_bytes(canonical_json(manifest))
    report = json.loads((fitted / "fit.json").read_bytes())
    report["candidates"][name].update(
        bundle_id=sha256(canonical_json(manifest)).hexdigest(),
        manifest_sha256=file_sha256(path / "manifest.json"),
    )
    if name == "prefix400_raw":
        report["candidates"]["logistic_regression"] = {
            **report["candidates"][name],
            "predictor": "logistic_regression",
        }
    for filename in (*ARTIFACT_FILES, "manifest.json"):
        p = path / filename
        report["files"][p.relative_to(fitted).as_posix()] = {
            "bytes": p.stat().st_size,
            "sha256": file_sha256(p),
        }
    (fitted / "fit.json").write_bytes(canonical_json(report))
    (fitted / "fit-complete.json").write_bytes(
        canonical_json({"stage_sha256": file_sha256(fitted / "fit.json")})
    )


@pytest.mark.parametrize("tamper", ["tree", "method"])
def test_consistent_checksums_cannot_relabel_tree_or_method(frontier_input, tmp_path, tamper):
    from ctr_platform.calibration import CalibrationMap

    protocol, prepared, parent, _final = frontier_input
    fitted = tmp_path / "fitted"
    fit_frontier(protocol, prepared, parent, fitted)
    name = "prefix025_raw" if tamper == "tree" else "prefix100_sigmoid"
    path = fitted / "bundles" / name
    if tamper == "tree":
        (path / "xgboost.ubj").write_bytes(
            (fitted / "bundles/prefix100_raw/xgboost.ubj").read_bytes()
        )
    else:
        (path / "calibrator.json").write_bytes(canonical_json(CalibrationMap("raw").to_dict()))
    reseal_candidate(fitted, name)
    with pytest.raises(ValueError, match="prefix|method|artifact"):
        confirm_frontier(
            protocol,
            None,
            fitted,
            tmp_path / "bad",
            acquire_data=lambda: pytest.fail("acquired mislabeled case"),
        )
    assert not (fitted / "confirmation-claim.json").exists()


def test_shared_exported_lr_must_be_the_selected_numeric_baseline(frontier_input, tmp_path):
    from ctr_platform.model_frontier import BUNDLES

    protocol, prepared, parent, _final = frontier_input
    fitted = tmp_path / "fitted"
    fit_frontier(protocol, prepared, parent, fitted)
    wrong = tmp_path / "wrong-linear.npz"
    np.savez_compressed(wrong, coefficients=np.zeros(128), intercept=np.asarray(0.0))
    for name in BUNDLES:
        path = fitted / "bundles" / name
        (path / "linear.npz").write_bytes(wrong.read_bytes())
        report = json.loads((path / "report.json").read_bytes())
        report["linear_artifact_sha256"] = file_sha256(path / "linear.npz")
        (path / "report.json").write_bytes(canonical_json(report))
        reseal_candidate(fitted, name)
    with pytest.raises(ValueError, match="selected baseline"):
        confirm_frontier(
            protocol,
            None,
            fitted,
            tmp_path / "bad",
            acquire_data=lambda: pytest.fail("acquired wrong LR"),
        )
    assert not (fitted / "confirmation-claim.json").exists()


def test_predicted_chunk_encodes_once_and_scores_four_native_models(frontier_input, tmp_path):
    from ctr_platform.data import parse_record
    from ctr_platform.features import FeatureEncoder
    from ctr_platform.model import ModelBundle
    from ctr_platform.model_frontier import _predictions, _verify_fit

    protocol, prepared, parent, final = frontier_input
    fitted = tmp_path / "fitted"
    fit_frontier(protocol, prepared, parent, fitted)
    _p, _m, _fit, _h, models, maps = _verify_fit(protocol, fitted)
    records = [parse_record(line) for line in final.read_bytes().splitlines()]
    transform = FeatureEncoder.transform
    margins = ModelBundle.predict_margins_encoded
    with (
        patch.object(FeatureEncoder, "transform", autospec=True, side_effect=transform) as encode,
        patch.object(
            ModelBundle, "predict_margins_encoded", autospec=True, side_effect=margins
        ) as native,
    ):
        predictions = _predictions(models, maps, records)
    assert encode.call_count == 1 and native.call_count == 4
    assert len({id(call.args[1]) for call in native.call_args_list}) == 1
    assert len(predictions) == 9


def test_invalid_confirmation_hash_is_claimed_before_data_access(
    frontier_input, tmp_path, monkeypatch
):
    protocol, prepared, parent, final = frontier_input
    fitted = tmp_path / "fitted"
    fit_frontier(protocol, prepared, parent, fitted)
    final.write_bytes(final.read_bytes() + b" ")
    opened = Path.open

    def guard(path, *args, **kwargs):
        if path == final:
            assert (fitted / "confirmation-claim.json").exists()
        return opened(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guard)
    with pytest.raises(ValueError, match="checksum"):
        confirm_frontier(protocol, final, fitted, tmp_path / "bad")
    assert not (tmp_path / "bad/complete.json").exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("prefix_rounds", [10, 100, 200, 400]),
        ("methods", ["raw", "beta"]),
        ("lr_cs", [0.1, 1, 10]),
        ("lr_fit_settings", {}),
        ("fit_settings", {}),
        ("primary_candidate", "prefix025_sigmoid"),
        ("cpu_budget_seconds", 1801),
    ],
)
def test_protocol_changes_rejected_before_development_records(
    frontier_input, tmp_path, monkeypatch, field, value
):
    protocol, prepared, parent, _final = frontier_input
    p = json.loads(protocol.read_bytes())
    p[field] = value
    protocol.write_bytes(canonical_json(p))
    opened = Path.open

    def guard(path, *args, **kwargs):
        if path in {prepared / (role + ".jsonl") for role in ("fit", "tune", "calibrate", "test")}:
            pytest.fail("invalid protocol opened source records")
        return opened(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guard)
    with pytest.raises(ValueError):
        fit_frontier(protocol, prepared, parent, tmp_path / "bad")


def test_post_parity_native_file_loss_prevents_fit_completion(
    frontier_input, tmp_path, monkeypatch
):
    from ctr_platform import model_frontier

    protocol, prepared, parent, _final = frontier_input
    original = model_frontier._api_parity

    def drop(path, *args):
        result = original(path, *args)
        if path.name == "prefix025_raw":
            (path / "xgboost.ubj").unlink()
        return result

    monkeypatch.setattr(model_frontier, "_api_parity", drop)
    with pytest.raises(ValueError, match="inventory|artifact"):
        fit_frontier(protocol, prepared, parent, tmp_path / "bad")
    assert not (tmp_path / "bad/fit-complete.json").exists()


def test_changed_source_and_bad_callback_arguments_do_not_consume_claim(
    frontier_input, tmp_path, monkeypatch
):
    protocol, prepared, parent, final = frontier_input
    fitted = tmp_path / "fitted"
    fit_frontier(protocol, prepared, parent, fitted)
    with pytest.raises(ValueError, match="exactly one"):
        confirm_frontier(
            protocol,
            final,
            fitted,
            tmp_path / "arguments",
            acquire_data=lambda: pytest.fail("acquired"),
        )
    monkeypatch.setattr(
        "ctr_platform.model_frontier._source_snapshot", lambda: {"fixture": "changed"}
    )
    with pytest.raises(ValueError, match="changed"):
        confirm_frontier(
            protocol,
            None,
            fitted,
            tmp_path / "changed",
            acquire_data=lambda: pytest.fail("acquired"),
        )
    assert not (fitted / "confirmation-claim.json").exists()
