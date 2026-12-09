"""Tiny actual-model stage seals, not real-data research findings."""

import copy
import json
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.calibration import FIT_SETTINGS
from ctr_platform.calibration_study import (
    confirm_calibration_study,
    fit_calibration_study,
    select_calibration_study,
)
from ctr_platform.model import load_bundle
from ctr_platform.training import TrainingConfig, train
from tests.support import fixture_splits


@pytest.fixture(autouse=True)
def declared_threads(monkeypatch):
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        monkeypatch.setenv(name, "1")
    # Other delegated work may edit unrelated source files while fixtures run.
    # A dedicated test below checks changed-source rejection explicitly.
    monkeypatch.setattr(
        "ctr_platform.calibration_study._source_snapshot", lambda: {"fixture": "frozen"}
    )


def encoded_records(manifest):
    records = []
    for entry in manifest["selection"]:
        for shard in entry["shards"]:
            for index in range(shard["rows_to_select"]):
                records.append(
                    {
                        "event_id": f"criteo/{entry['day']}/{Path(shard['path']).name}/{index}",
                        "event_time": entry["day"] + "T00:00:00Z",
                        "label": int((index % 2) != (index % 5 == 0)),
                        "features": {
                            "site": "news" if index % 2 else "shop",
                            "count": float(index % 7),
                        },
                    }
                )
    return b"".join(canonical_json(item) + b"\n" for item in records)


@pytest.fixture
def study_input(tmp_path):
    original = json.loads(
        (Path(__file__).resolve().parents[1] / "configs/ml-followup-protocol.json").read_bytes()
    )
    old = copy.deepcopy(original)
    for entry in old["selection"]:
        for shard in entry["shards"]:
            shard["rows_to_select"] = 8
    old["intended_rows"] = 128
    historical = tmp_path / "historical"
    historical.mkdir()
    write_json(historical / "protocol.json", old)
    old_cal = {**old, "selection": [d for d in old["selection"] if d["day"] == "2015-02-19"]}
    (historical / "calibrate.jsonl").write_bytes(encoded_records(old_cal))
    roles = {}
    for role in ("fit", "tune", "calibrate", "test"):
        roles[role] = {
            "file": role + ".jsonl",
            "count": {"fit": 48, "tune": 16, "calibrate": 16, "test": 48}[role],
            "sha256": file_sha256(historical / "calibrate.jsonl")
            if role == "calibrate"
            else "0" * 64,
        }
    write_json(
        historical / "prepared.json",
        {
            "format_version": 1,
            "protocol": old,
            "protocol_sha256": file_sha256(historical / "protocol.json"),
            "roles": roles,
        },
    )
    base = tmp_path / "development/bundle"
    train(
        fixture_splits(),
        {"source": "synthetic fixture"},
        base,
        TrainingConfig(n_features=128, max_rounds=6, early_stopping_rounds=2),
    )
    bundle = load_bundle(base)
    write_json(
        base.parent / "selection.json",
        {
            "bundle_id": bundle.bundle_id,
            "prepared_sha256": file_sha256(historical / "prepared.json"),
            "protocol_sha256": file_sha256(historical / "protocol.json"),
        },
    )
    write_json(
        base.parent / "selection-complete.json",
        {
            "bundle_id": bundle.bundle_id,
            "selection_sha256": file_sha256(base.parent / "selection.json"),
        },
    )
    fresh = {
        "protocol_version": 1,
        "source": old["source"],
        "revision": old["revision"],
        "seed": 20261209,
        "selection": [],
    }
    for label in range(23, 28):
        day = f"2015-02-{label}"
        entry = copy.deepcopy(old["selection"][0])
        entry["day"] = day
        entry["listing_url"] = entry["listing_url"].replace("2015-02-15", day)
        for shard in entry["shards"]:
            shard["path"] = shard["path"].replace("2015-02-15", day)
        fresh["selection"].append(entry)
    fresh["selected_source_bytes"] = sum(
        s["bytes"] for d in fresh["selection"] for s in d["shards"]
    )
    fresh["intended_rows"] = 80
    assignments = {
        "calibration": ["2015-02-23"],
        "selection": ["2015-02-24"],
        "confirmation": [f"2015-02-{d}" for d in (25, 26, 27)],
    }
    role_manifests, role_paths = {}, {}
    for role, days in assignments.items():
        selected = [d for d in fresh["selection"] if d["day"] in days]
        manifest = {
            **fresh,
            "selection": selected,
            "intended_rows": sum(s["rows_to_select"] for d in selected for s in d["shards"]),
            "selected_source_bytes": sum(s["bytes"] for d in selected for s in d["shards"]),
        }
        manifest_path = tmp_path / (role + "-manifest.json")
        write_json(manifest_path, manifest)
        directory = tmp_path / role
        directory.mkdir()
        data = directory / "records.jsonl"
        data.write_bytes(encoded_records(manifest))
        write_json(
            directory / "provenance.json",
            {
                "manifest": manifest,
                "manifest_sha256": file_sha256(manifest_path),
                "canonical_sha256": file_sha256(data),
                "sampler_version": "python-random-sample-sorted-v1",
                "total_rows": manifest["intended_rows"],
            },
        )
        role_manifests[role] = {"path": manifest_path.name, "sha256": file_sha256(manifest_path)}
        role_paths[role] = data
    protocol = {
        "protocol_version": 1,
        "source": fresh["source"],
        "revision": fresh["revision"],
        "seed": fresh["seed"],
        "roles": assignments,
        "sampling_manifest": fresh,
        "role_manifests": role_manifests,
        "role_manifest_sha256": {r: m["sha256"] for r, m in role_manifests.items()},
        "historical": {
            "day": "2015-02-19",
            "count": 16,
            "sha256": file_sha256(historical / "calibrate.jsonl"),
            "prepared_manifest_sha256": file_sha256(historical / "prepared.json"),
            "allowed_shards": [s["path"] for d in old_cal["selection"] for s in d["shards"]],
        },
        "base_bundle_manifest_sha256": file_sha256(base / "manifest.json"),
        "base_selection_sha256": file_sha256(base.parent / "selection.json"),
        "base_selection_complete_sha256": file_sha256(base.parent / "selection-complete.json"),
        "window_rows": 16,
        "historical_subset_count": 8,
        "calibration_subset_count": 8,
        "cpu_budget_seconds": 1200,
        "methods": ["sigmoid", "isotonic", "beta"],
        "fit_settings": dict(FIT_SETTINGS),
        "candidate_order": [
            "raw",
            "recent_sigmoid",
            "recent_isotonic",
            "recent_beta",
            "pooled_sigmoid",
            "pooled_isotonic",
            "pooled_beta",
        ],
    }
    path = tmp_path / "protocol.json"
    write_json(path, protocol)
    return path, role_paths, historical / "calibrate.jsonl", base


def fitted(study_input, tmp_path):
    protocol, roles, old, base = study_input
    output = tmp_path / "fitted"
    result = fit_calibration_study(protocol, roles["calibration"], old, base, output)
    return output, result


def test_fitting_never_reads_later_rows_and_seals_seven_bundles(study_input, tmp_path, monkeypatch):
    protocol, roles, old, base = study_input
    original = Path.open

    def guarded(path, *args, **kwargs):
        if path in (roles["selection"], roles["confirmation"]):
            raise AssertionError("fitting accessed later records")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "open", guarded)
        result = fit_calibration_study(
            protocol, roles["calibration"], old, base, tmp_path / "fitted"
        )
    assert list(result["candidates"]) == json.loads(protocol.read_bytes())["candidate_order"]
    assert len(result["trials"]) == 6
    assert (tmp_path / "fitted/fit-complete.json").exists()
    assert not result["selection_records_read"]


def test_actual_three_stage_study_claims_precede_acquisition_and_no_retries(study_input, tmp_path):
    protocol, roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)

    def selection_data():
        assert (fit_dir / "selection-claim.json").exists()
        return roles["selection"]

    selected_dir = tmp_path / "selected"
    selected = select_calibration_study(
        protocol, None, fit_dir, selected_dir, acquire_data=selection_data
    )
    assert selected["selected_candidate"] in selected["candidate_order"]

    def final_data():
        assert (selected_dir / "confirmation-claim.json").exists()
        return roles["confirmation"]

    report = confirm_calibration_study(
        protocol, None, fit_dir, selected_dir, tmp_path / "final", acquire_data=final_data
    )
    assert report["support"]["count"] == 48
    assert report["baseline"] == "raw"
    assert len(report["pooled"]) == 9
    assert report["primary_comparison"]["candidate"] == selected["selected_candidate"]
    with pytest.raises(FileExistsError):
        confirm_calibration_study(
            protocol, roles["confirmation"], fit_dir, selected_dir, tmp_path / "retry"
        )


def test_candidate_tamper_blocks_before_selection_callback(study_input, tmp_path):
    protocol, _roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    path = fit_dir / "bundles/raw/calibrator.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="checksum|seal|changed"):
        select_calibration_study(
            protocol,
            None,
            fit_dir,
            tmp_path / "selected",
            acquire_data=lambda: pytest.fail("opened selection"),
        )
    assert not (fit_dir / "selection-claim.json").exists()


def test_failed_final_acquisition_consumes_claim(study_input, tmp_path):
    protocol, roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    selected_dir = tmp_path / "selected"
    select_calibration_study(protocol, roles["selection"], fit_dir, selected_dir)

    def fail():
        raise OSError("fixture acquisition failed")

    with pytest.raises(OSError, match="acquisition failed"):
        confirm_calibration_study(
            protocol, None, fit_dir, selected_dir, tmp_path / "failed", acquire_data=fail
        )
    assert (selected_dir / "confirmation-claim.json").exists()
    assert (tmp_path / "failed/failure.json").exists()
    with pytest.raises(FileExistsError):
        confirm_calibration_study(
            protocol, roles["confirmation"], fit_dir, selected_dir, tmp_path / "retry"
        )


@pytest.mark.parametrize("mutation", ["duplicate", "wrong-role"])
def test_wrong_day_or_duplicate_canonical_identity_fails_before_fitting(
    study_input, tmp_path, mutation
):
    protocol, roles, old, base = study_input
    data = roles["calibration"]
    lines = data.read_bytes().splitlines(keepends=True)
    if mutation == "duplicate":
        data.write_bytes(lines[0] + lines[0] + b"".join(lines[2:]))
    else:
        data.write_bytes(data.read_bytes().replace(b"2015-02-23", b"2015-02-24"))
    provenance = json.loads(data.with_name("provenance.json").read_bytes())
    provenance["canonical_sha256"] = file_sha256(data)
    data.with_name("provenance.json").write_bytes(canonical_json(provenance))
    with pytest.raises(ValueError, match="duplicate|identity"):
        fit_calibration_study(protocol, data, old, base, tmp_path / "failed")


def test_fixed_fit_budget_and_exact_raw_first_tie_order(study_input, tmp_path):
    from ctr_platform import calibration_study

    protocol, roles, _old, _base = study_input
    with patch(
        "ctr_platform.calibration_study.fit_calibrator", wraps=calibration_study.fit_calibrator
    ) as fit:
        fit_dir, _ = fitted(study_input, tmp_path)
    assert fit.call_count == 6
    original = calibration_study._predictions

    def same_probabilities(*args):
        result = original(*args)
        for name in calibration_study.CANDIDATES:
            result[name] = result["raw"].copy()
        return result

    with patch("ctr_platform.calibration_study._predictions", side_effect=same_probabilities):
        selected = select_calibration_study(
            protocol, roles["selection"], fit_dir, tmp_path / "selected"
        )
    assert selected["selected_candidate"] == "raw"


def test_protocol_change_during_fits_prevents_completion(study_input, tmp_path, monkeypatch):
    from ctr_platform import calibration_study

    protocol, roles, old, base = study_input
    original = calibration_study.fit_calibrator
    changed = False

    def mutate(*args):
        nonlocal changed
        result = original(*args)
        if not changed:
            protocol.write_bytes(protocol.read_bytes() + b" ")
            changed = True
        return result

    monkeypatch.setattr(calibration_study, "fit_calibrator", mutate)
    with pytest.raises(ValueError, match="changed"):
        fit_calibration_study(protocol, roles["calibration"], old, base, tmp_path / "failed")
    assert not (tmp_path / "failed/fit-complete.json").exists()


def test_all_maps_share_one_tree_margin_pass_per_chunk(study_input):
    from ctr_platform.calibration import CalibrationMap
    from ctr_platform.calibration_study import CANDIDATES, _predictions
    from ctr_platform.data import parse_record
    from ctr_platform.model import ModelBundle

    _protocol, roles, _old, base = study_input
    records = [parse_record(line) for line in roles["selection"].read_bytes().splitlines()]
    bundle = load_bundle(base)
    original = ModelBundle.predict_margins_encoded
    with patch.object(
        ModelBundle, "predict_margins_encoded", autospec=True, side_effect=original
    ) as margins:
        result = _predictions(bundle, {name: CalibrationMap("raw") for name in CANDIDATES}, records)
    assert margins.call_count == 1
    assert len(result) == 9


def test_bad_acquisition_arguments_do_not_consume_selection(study_input, tmp_path):
    protocol, roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    with pytest.raises(ValueError, match="exactly one"):
        select_calibration_study(
            protocol,
            roles["selection"],
            fit_dir,
            tmp_path / "bad",
            acquire_data=lambda: pytest.fail("acquired"),
        )
    assert not (fit_dir / "selection-claim.json").exists()


def test_changed_source_rejects_before_selection_access(study_input, tmp_path, monkeypatch):
    protocol, _roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    monkeypatch.setattr(
        "ctr_platform.calibration_study._source_snapshot", lambda: {"fixture": "changed"}
    )
    with pytest.raises(ValueError, match="changed"):
        select_calibration_study(
            protocol,
            None,
            fit_dir,
            tmp_path / "selected",
            acquire_data=lambda: pytest.fail("acquired"),
        )
    assert not (fit_dir / "selection-claim.json").exists()


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("protocol_version", True, "unsupported"),
        ("methods", ["beta", "sigmoid", "isotonic"], "family/order"),
        ("fit_settings", {}, "solver settings"),
        ("cpu_budget_seconds", 3601, "one hour"),
        ("window_rows", 15, "row budgets"),
        ("selection_tie_tolerance", 1e-8, "exact ties"),
        ("roles", {}, "three explicit"),
        ("fit_attempts", 7, "six fits"),
        ("selection_metric", "brier_score", "log-loss"),
        ("bootstrap", {"resamples": 1}, "bootstrap"),
        ("max_source_bytes", 1_000_000_001, "1 GB"),
    ],
)
def test_changed_protocol_policies_fail_before_role_access(
    study_input, tmp_path, monkeypatch, field, value, reason
):
    protocol, roles, old, base = study_input
    payload = json.loads(protocol.read_bytes())
    payload[field] = value
    protocol.write_bytes(canonical_json(payload))
    original = Path.open

    def guarded(path, *args, **kwargs):
        if path in (*roles.values(), old):
            pytest.fail("invalid protocol opened records")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    with pytest.raises(ValueError, match=reason):
        fit_calibration_study(protocol, roles["calibration"], old, base, tmp_path / "failed")


def test_role_subview_and_historical_eligibility_are_not_inferred_from_filenames(
    study_input, tmp_path
):
    protocol, roles, old, base = study_input
    original = protocol.read_bytes()
    for index, mutation in enumerate(
        (
            lambda p: p["role_manifests"]["calibration"].update(sha256="0" * 64),
            lambda p: p["sampling_manifest"].update(seed=1),
            lambda p: p["sampling_manifest"].update(selected_source_bytes=1),
            lambda p: p["sampling_manifest"].update(intended_rows=1),
            lambda p: p["historical"].update(day="2015-02-23"),
            lambda p: p["historical"].update(count=1),
        )
    ):
        payload = json.loads(original)
        mutation(payload)
        protocol.write_bytes(canonical_json(payload))
        with pytest.raises(ValueError):
            fit_calibration_study(
                protocol, roles["calibration"], old, base, tmp_path / f"failed-{index}"
            )


def test_budget_or_solver_failure_never_falls_back_to_another_candidate(study_input, tmp_path):
    protocol, roles, old, base = study_input
    with (
        patch("ctr_platform.calibration_study.time.process_time", side_effect=[0, 1201]),
        patch("ctr_platform.calibration_study.fit_calibrator") as fit,
    ):
        with pytest.raises(TimeoutError, match="CPU budget"):
            fit_calibration_study(protocol, roles["calibration"], old, base, tmp_path / "budget")
        fit.assert_not_called()
    with patch(
        "ctr_platform.calibration_study.fit_calibrator",
        side_effect=RuntimeError("fixture nonconvergence"),
    ) as fit:
        with pytest.raises(RuntimeError, match="nonconvergence"):
            fit_calibration_study(protocol, roles["calibration"], old, base, tmp_path / "solver")
        assert fit.call_count == 1
    assert (tmp_path / "solver/trials/recent_sigmoid-failed.json").exists()
    assert not (tmp_path / "solver/fit-complete.json").exists()


def test_confirmation_claim_precedes_canonical_hash_even_when_bytes_are_bad(
    study_input, tmp_path, monkeypatch
):
    protocol, roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    selected = tmp_path / "selected"
    select_calibration_study(protocol, roles["selection"], fit_dir, selected)
    roles["confirmation"].write_bytes(roles["confirmation"].read_bytes() + b" ")
    original = Path.open

    def guarded(path, *args, **kwargs):
        if path == roles["confirmation"]:
            assert (selected / "confirmation-claim.json").exists()
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    with pytest.raises(ValueError, match="checksum"):
        confirm_calibration_study(
            protocol, roles["confirmation"], fit_dir, selected, tmp_path / "failed"
        )
    assert not (tmp_path / "failed/complete.json").exists()


def test_fitting_input_mutation_after_loading_prevents_any_selection(study_input, tmp_path):
    protocol, roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    roles["calibration"].write_bytes(roles["calibration"].read_bytes() + b" ")
    with pytest.raises(ValueError, match="input.*changed"):
        select_calibration_study(
            protocol,
            None,
            fit_dir,
            tmp_path / "selected",
            acquire_data=lambda: pytest.fail("acquired"),
        )
    assert not (fit_dir / "selection-claim.json").exists()


def test_metadata_bounds_and_native_thread_declaration(tmp_path, study_input, monkeypatch):
    protocol, roles, old, base = study_input
    huge = tmp_path / "oversized.json"
    huge.write_bytes(b" " * 8_388_609)
    with pytest.raises(ValueError, match="8 MiB"):
        fit_calibration_study(huge, roles["calibration"], old, base, tmp_path / "oversized")
    monkeypatch.delenv("OMP_NUM_THREADS")
    with pytest.raises(ValueError, match="native threads"):
        fit_calibration_study(
            protocol, roles["calibration"], old, base, tmp_path / "thread-declaration"
        )


def test_failure_reporting_cannot_replace_existing_fatal_identity(tmp_path):
    from ctr_platform.calibration_study import _failure

    primary = KeyboardInterrupt("original")
    with patch(
        "ctr_platform.calibration_study.write_json", side_effect=KeyboardInterrupt("report")
    ):
        _failure(tmp_path, primary)
    assert "KeyboardInterrupt" in primary.__notes__[0]


def test_missing_bundle_file_after_parity_prevents_fit_seal(study_input, tmp_path, monkeypatch):
    from ctr_platform import calibration_study

    protocol, roles, old, base = study_input
    original = calibration_study._api_parity

    def remove_after_parity(path, *args):
        result = original(path, *args)
        if path.name == "raw":
            (path / "xgboost.ubj").unlink()
        return result

    monkeypatch.setattr(calibration_study, "_api_parity", remove_after_parity)
    with pytest.raises(ValueError, match="inventory|artifact"):
        fit_calibration_study(protocol, roles["calibration"], old, base, tmp_path / "failed")
    assert not (tmp_path / "failed/fit-complete.json").exists()


def test_missing_or_unlisted_candidate_file_blocks_before_acquisition(study_input, tmp_path):
    protocol, _roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    stray = fit_dir / "bundles/raw/unlisted.txt"
    stray.write_text("not a declared artifact")
    with pytest.raises(ValueError, match="inventory|artifact"):
        select_calibration_study(
            protocol,
            None,
            fit_dir,
            tmp_path / "stray",
            acquire_data=lambda: pytest.fail("acquired selection"),
        )
    stray.unlink()
    (fit_dir / "bundles/raw/xgboost.ubj").unlink()
    with pytest.raises(ValueError, match="inventory|artifact"):
        select_calibration_study(
            protocol,
            None,
            fit_dir,
            tmp_path / "missing",
            acquire_data=lambda: pytest.fail("acquired selection"),
        )
    assert not (fit_dir / "selection-claim.json").exists()


def test_stage_checksum_and_returned_metadata_use_identical_bytes(tmp_path, monkeypatch):
    from ctr_platform import calibration_study

    original = {"marker": "original sealed body"}
    write_json(tmp_path / "fit.json", original)
    expected_hash = file_sha256(tmp_path / "fit.json")
    write_json(tmp_path / "fit-complete.json", {"stage_sha256": expected_hash})
    read = calibration_study._read

    def mutate_after_anchor(path):
        result = read(path)
        if path.name == "fit-complete.json":
            (tmp_path / "fit.json").write_bytes(canonical_json({"marker": "unsealed changed body"}))
        return result

    monkeypatch.setattr(calibration_study, "_read", mutate_after_anchor)
    payload, actual_hash = calibration_study._stage(tmp_path, "fit")
    assert payload == original
    assert actual_hash == expected_hash
    assert file_sha256(tmp_path / "fit.json") != expected_hash


def test_calibrator_decoding_is_bound_to_manifest_bytes_before_acquisition(
    study_input, tmp_path, monkeypatch
):
    from ctr_platform import calibration_study

    protocol, _roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    original = calibration_study._artifact_seals

    def mutate_after_inventory(directory):
        result = original(directory)
        path = directory / "bundles/raw/calibrator.json"
        path.write_bytes(path.read_bytes() + b" ")
        return result

    monkeypatch.setattr(calibration_study, "_artifact_seals", mutate_after_inventory)
    with pytest.raises(ValueError, match="checksum"):
        select_calibration_study(
            protocol,
            None,
            fit_dir,
            tmp_path / "selected",
            acquire_data=lambda: pytest.fail("acquired unsealed map"),
        )
    assert not (fit_dir / "selection-claim.json").exists()


def test_self_consistent_candidate_bytes_cannot_change_declared_method(study_input, tmp_path):
    from ctr_platform.calibration import CalibrationMap

    protocol, _roles, _old, _base = study_input
    fit_dir, _ = fitted(study_input, tmp_path)
    candidate = fit_dir / "bundles/recent_sigmoid"
    (candidate / "calibrator.json").write_bytes(canonical_json(CalibrationMap("raw").to_dict()))
    manifest = json.loads((candidate / "manifest.json").read_bytes())
    manifest["files"]["calibrator.json"] = file_sha256(candidate / "calibrator.json")
    (candidate / "manifest.json").write_bytes(canonical_json(manifest))
    report = json.loads((fit_dir / "fit.json").read_bytes())
    report["candidates"]["recent_sigmoid"].update(
        manifest_sha256=file_sha256(candidate / "manifest.json"),
        bundle_id=sha256(canonical_json(manifest)).hexdigest(),
    )
    for filename in ("calibrator.json", "manifest.json"):
        path = candidate / filename
        report["files"][path.relative_to(fit_dir).as_posix()] = {
            "bytes": path.stat().st_size,
            "sha256": file_sha256(path),
        }
    (fit_dir / "fit.json").write_bytes(canonical_json(report))
    (fit_dir / "fit-complete.json").write_bytes(
        canonical_json({"stage_sha256": file_sha256(fit_dir / "fit.json")})
    )
    with pytest.raises(ValueError, match="method"):
        select_calibration_study(
            protocol,
            None,
            fit_dir,
            tmp_path / "selected",
            acquire_data=lambda: pytest.fail("acquired for a mislabeled calibration method"),
        )
    assert not (fit_dir / "selection-claim.json").exists()
