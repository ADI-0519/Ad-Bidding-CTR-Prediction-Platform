"""Synthetic sealed inputs exercise the real budget study before any fresh data."""

import copy
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.budget_study import _verify_fit, confirm_budget_study, fit_budget_study
from ctr_platform.model_frontier import fit_frontier
from tests.test_calibration_study import encoded_records
from tests.test_model_frontier import frontier_input  # noqa: F401 -- shared pytest fixture


@pytest.fixture(autouse=True)
def budget_runtime(monkeypatch):
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        monkeypatch.setenv(name, "1")
    for name in (
        "ctr_platform.model_frontier._source_snapshot",
        "ctr_platform.budget_study._source_snapshot",
    ):
        monkeypatch.setattr(name, lambda: {"fixture": "frozen"})


@pytest.fixture
def budget_input(frontier_input, tmp_path):  # noqa: F811 -- shared pytest fixture dependency
    old_protocol, prepared, parent, old_final = frontier_input
    old = json.loads(old_protocol.read_bytes())
    linear_fit = tmp_path / "linear-fit"
    fit_frontier(old_protocol, prepared, parent, linear_fit)
    linear_path = linear_fit / "bundles/prefix400_raw"
    selection = json.loads((linear_fit / "lr-selection.json").read_bytes())
    fresh = copy.deepcopy(
        json.loads((old_final.parent / "provenance.json").read_bytes())["manifest"]
    )
    fresh["seed"] = 20261211
    for day, label in zip(
        fresh["selection"], ("2015-03-03", "2015-03-04", "2015-03-05"), strict=True
    ):
        previous = day["day"]
        day["day"] = label
        day["listing_url"] = day["listing_url"].replace(previous, label)
        for shard in day["shards"]:
            shard["path"] = shard["path"].replace(previous, label)
    manifest = tmp_path / "budget-sampling.json"
    write_json(manifest, fresh)
    final = tmp_path / "budget-source"
    final.mkdir()
    data = final / "records.jsonl"
    data.write_bytes(encoded_records(fresh))
    write_json(
        final / "provenance.json",
        {
            "sampler_version": "python-random-sample-sorted-v1",
            "manifest": fresh,
            "manifest_sha256": file_sha256(manifest),
            "total_rows": fresh["intended_rows"],
            "canonical_sha256": file_sha256(data),
        },
    )
    protocol = json.loads(
        (Path(__file__).resolve().parents[1] / "configs/budget-study-protocol.json").read_bytes()
    )
    for key in (
        "prepared_manifest_sha256",
        "base_bundle_manifest_sha256",
        "base_selection_sha256",
        "base_selection_complete_sha256",
    ):
        protocol[key] = old[key]
    protocol["role_manifests"] = {
        "confirmation": {"path": manifest.name, "sha256": file_sha256(manifest)}
    }
    protocol["sampling_manifest"] = fresh
    protocol["linear_reference"] = {
        "fit_sha256": file_sha256(linear_fit / "fit.json"),
        "bundle_manifest_sha256": file_sha256(linear_path / "manifest.json"),
        "selection_sha256": file_sha256(linear_fit / "lr-selection.json"),
        "numeric_parameters_sha256": selection["numeric_parameters_sha256"],
    }
    path = tmp_path / "budget-protocol.json"
    write_json(path, protocol)
    return path, prepared, parent, linear_path, data


def fit_fixture(inputs, tmp_path):
    protocol, prepared, parent, linear, _data = inputs
    output = tmp_path / "budget-fit"
    report = fit_budget_study(protocol, prepared, parent, linear, output)
    return output, report


def test_real_budget_fit_selects_all48_and_never_fits_lr_or_reads_new_data(budget_input, tmp_path):
    protocol, _prepared, _parent, _linear, final = budget_input
    opened = Path.open

    def guard(path, *args, **kwargs):
        if path == final or path.name == "test.jsonl":
            raise AssertionError("held-out records opened in development")
        return opened(path, *args, **kwargs)

    with (
        patch.object(Path, "open", guard),
        patch(
            "ctr_platform.training.LogisticRegression.fit", side_effect=AssertionError("LR refit")
        ),
    ):
        output, report = fit_fixture(budget_input, tmp_path)
    assert report["training_calls"] == 12 and report["validation_candidates"] == 48
    assert report["linear_training_calls"] == 0 and not report["confirmation_records_read"]
    assert len(report["files"]) == 77
    assert len(report["trials"]) == 12
    verified = _verify_fit(protocol, output)
    assert set(verified[4]) == {25, 100, 200, 400}
    for budget, index in report["selected_indices"].items():
        assert index == min(
            range(12), key=lambda i: report["trials"][i]["budget_tune_log_loss"][budget]
        )


def test_claim_precedes_lazy_acquisition_and_confirmation_is_once_only(budget_input, tmp_path):
    protocol, _prepared, _parent, _linear, final = budget_input
    fitted, fit = fit_fixture(budget_input, tmp_path)
    calls = []

    def acquire():
        assert (fitted / "confirmation-claim.json").is_file()
        calls.append(1)
        return final

    report = confirm_budget_study(
        protocol, None, fitted, tmp_path / "confirmation", acquire_data=acquire
    )
    assert len(calls) == 1 and report["support"]["count"] == 48
    assert report["primary_comparison"]["candidate"] == "budget100_sigmoid"
    assert set(report["pooled"]) == set(fit["candidates"])
    with pytest.raises(FileExistsError):
        confirm_budget_study(protocol, None, fitted, tmp_path / "second", acquire_data=acquire)
    assert len(calls) == 1


def test_failed_acquisition_consumes_claim_and_keeps_failure(budget_input, tmp_path):
    fitted, _fit = fit_fixture(budget_input, tmp_path)
    protocol = budget_input[0]
    with pytest.raises(RuntimeError, match="download failed"):
        confirm_budget_study(
            protocol,
            None,
            fitted,
            tmp_path / "confirmation",
            acquire_data=lambda: (_ for _ in ()).throw(RuntimeError("download failed")),
        )
    assert (tmp_path / "confirmation/failure.json").exists()
    with pytest.raises(FileExistsError):
        confirm_budget_study(
            protocol, None, fitted, tmp_path / "second", acquire_data=lambda: pytest.fail("retry")
        )


def test_inventory_or_source_drift_rejects_before_acquisition(budget_input, tmp_path, monkeypatch):
    fitted, _fit = fit_fixture(budget_input, tmp_path)
    (fitted / "trajectories/extra.ubj").write_bytes(b"extra")
    with pytest.raises(ValueError, match="inventory"):
        confirm_budget_study(
            budget_input[0],
            None,
            fitted,
            tmp_path / "confirmation",
            acquire_data=lambda: pytest.fail("acquired"),
        )
    assert not (fitted / "confirmation-claim.json").exists()
    (fitted / "trajectories/extra.ubj").unlink()
    monkeypatch.setattr("ctr_platform.budget_study._source_snapshot", lambda: {"changed": True})
    with pytest.raises(ValueError, match="source"):
        confirm_budget_study(
            budget_input[0],
            None,
            fitted,
            tmp_path / "confirmation",
            acquire_data=lambda: pytest.fail("acquired"),
        )


def test_preload_role_edit_is_not_adopted_as_a_new_input_seal(budget_input, tmp_path):
    from ctr_platform.budget_study import _development as original

    protocol, prepared, parent, linear, _data = budget_input

    def load_then_edit(*args):
        result = original(*args)
        with (prepared / "fit.jsonl").open("ab") as stream:
            stream.write(b" ")
        return result

    with (
        patch("ctr_platform.budget_study._development", side_effect=load_then_edit),
        patch(
            "ctr_platform.budget_study.fit_budget_boosters",
            side_effect=AssertionError("fit started"),
        ),
    ):
        with pytest.raises(ValueError, match="seal changed"):
            fit_budget_study(protocol, prepared, parent, linear, tmp_path / "budget-fit")
    assert not (tmp_path / "budget-fit/fit-complete.json").exists()


def test_actual_cost_mode_accepts_real_budget_fit_schema(budget_input, tmp_path, monkeypatch):
    import ctr_platform.calibration_efficiency as component
    from ctr_platform.data import parse_record
    from tests.test_calibration_efficiency import FakeProcess

    fitted, fit = fit_fixture(budget_input, tmp_path)
    protocol, prepared = budget_input[:2]
    process = FakeProcess()
    monkeypatch.setattr(component.psutil, "Process", lambda: process)
    monkeypatch.setattr(component, "_runtime", lambda: {"scope": "synthetic counters"})
    monkeypatch.setattr(component, "_source_snapshot", lambda: {"fixture": "frozen"})
    with (prepared / "calibrate.jsonl").open("rb") as stream:
        rows = [parse_record(stream.readline()).features]
    report = component.benchmark_calibration_bundles(
        {name: fitted / entry["path"] for name, entry in fit["candidates"].items()},
        rows,
        tmp_path / "component",
        budget_fit=(protocol, fitted),
        predictors={name: entry["predictor"] for name, entry in fit["candidates"].items()},
        repeats=1,
        calls_per_case=1,
        warmup_calls=0,
        batch_sizes=(1,),
        cpu_id=8,
    )
    assert report["status"] == "completed" and report["measured_calls"] == 9
    assert report["lineage_mode"] == "independent_budget_selection"
    assert process.mask == [8, 9]


@pytest.mark.parametrize(
    "change",
    [
        ("round_budgets", [25, 100]),
        ("training_seed", 1),
        ("cpu_budget_seconds", 1801),
        ("max_source_bytes", 1_000_000_001),
        ("bootstrap", {"seed": 42, "resamples": 2000}),
        ("linear_reference", {"unexpected": "0" * 64}),
    ],
)
def test_invalid_design_rejects_before_any_role_or_native_work(tmp_path, change):
    root = Path(__file__).resolve().parents[1]
    protocol = json.loads((root / "configs/budget-study-protocol.json").read_bytes())
    protocol["role_manifests"]["confirmation"]["path"] = str(
        root / "configs/budget-confirmation-sampling.json"
    )
    protocol[change[0]] = change[1]
    path = tmp_path / "protocol.json"
    write_json(path, protocol)
    with patch("ctr_platform.budget_study._development", side_effect=AssertionError("roles read")):
        with pytest.raises(ValueError):
            fit_budget_study(
                path, tmp_path / "absent", tmp_path / "base", tmp_path / "linear", tmp_path / "out"
            )
    assert not (tmp_path / "out").exists()


def rewrite_fit(fitted, report):
    from ctr_platform.budget_study import _inventory

    report["files"] = _inventory(fitted)
    (fitted / "fit.json").write_bytes(canonical_json(report) + b"\n")
    (fitted / "fit-complete.json").write_bytes(
        canonical_json({"stage_sha256": file_sha256(fitted / "fit.json")}) + b"\n"
    )


def test_consistently_rehashed_wrong_map_and_selection_still_fail(budget_input, tmp_path):
    fitted, fit = fit_fixture(budget_input, tmp_path)
    name = "budget100_sigmoid"
    path = fitted / fit["candidates"][name]["path"]
    mapping = json.loads((path / "calibrator.json").read_bytes())
    mapping["parameters"][1] += 0.5
    (path / "calibrator.json").write_bytes(canonical_json(mapping))
    manifest = json.loads((path / "manifest.json").read_bytes())
    manifest["files"]["calibrator.json"] = file_sha256(path / "calibrator.json")
    (path / "manifest.json").write_bytes(canonical_json(manifest))
    fit["candidates"][name]["manifest_sha256"] = file_sha256(path / "manifest.json")
    from hashlib import sha256

    fit["candidates"][name]["bundle_id"] = sha256(canonical_json(manifest)).hexdigest()
    rewrite_fit(fitted, fit)
    with pytest.raises(ValueError, match="calibration differs"):
        confirm_budget_study(
            budget_input[0],
            None,
            fitted,
            tmp_path / "confirmation",
            acquire_data=lambda: pytest.fail("acquired"),
        )
    assert not (fitted / "confirmation-claim.json").exists()
    fit["selected_indices"]["100"] = (fit["selected_indices"]["100"] + 1) % 12
    rewrite_fit(fitted, fit)
    with pytest.raises(ValueError, match="selections differ"):
        _verify_fit(budget_input[0], fitted)
