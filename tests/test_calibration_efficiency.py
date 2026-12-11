"""Tiny component correctness fixtures, never performance or research evidence."""

import json
import shutil
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
import xgboost as xgb

import ctr_platform.calibration_efficiency as component
from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.calibration import CalibrationMap
from ctr_platform.model import load_bundle
from ctr_platform.training import TrainingConfig, train
from tests.support import fixture_splits


class FakeProcess:
    def __init__(self):
        self.mask = [8, 9]
        self.assignments = []
        self.fail_restore = False

    def cpu_affinity(self, mask=None):
        if mask is None:
            return list(self.mask)
        if self.fail_restore and mask == [8, 9]:
            raise OSError("restore failed")
        self.assignments.append(list(mask))
        self.mask = list(mask)

    def memory_info(self):
        return SimpleNamespace(rss=4096)


@pytest.fixture(scope="module")
def real_bundle(tmp_path_factory):
    root = tmp_path_factory.mktemp("component-model")
    path = root / "bundle"
    train(
        fixture_splits(24),
        {"source": "synthetic correctness fixture"},
        path,
        TrainingConfig(n_features=64, max_rounds=4, early_stopping_rounds=2),
    )
    return path


@pytest.fixture
def context(monkeypatch):
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        monkeypatch.setenv(key, "1")
    process = FakeProcess()
    monkeypatch.setattr(component.psutil, "Process", lambda: process)
    monkeypatch.setattr(component, "_runtime", lambda: {"scope": "test fixture"})
    monkeypatch.setattr(component, "_source_snapshot", lambda: {"sha256": "fixture", "files": {}})
    return process


def rows():
    return [record.features for record in fixture_splits(4)["calibrate"]]


def run(path, output, **kwargs):
    return component.benchmark_calibration_bundles(
        {"raw": path, "lr": path},
        rows(),
        output,
        predictors={"raw": "xgboost_raw", "lr": "logistic_regression"},
        repeats=2,
        calls_per_case=3,
        warmup_calls=1,
        batch_sizes=(1, 2),
        **kwargs,
    )


def test_real_encoded_api_schedule_conservation_and_restore(real_bundle, context, tmp_path):
    before = {p.name: file_sha256(p) for p in real_bundle.iterdir()}
    output = tmp_path / "result"
    result = run(real_bundle, output)
    assert result["status"] == "completed"
    assert result["measured_calls"] == 24
    assert result["measured_encoded_rows"] == 36
    assert len(result["blocks"]) == 8
    assert context.assignments == [[8], [8, 9]]
    assert context.mask == [8, 9]
    assert {p.name: file_sha256(p) for p in real_bundle.iterdir()} == before
    plan = json.loads((output / "plan.json").read_bytes())
    for size in (1, 2):
        schedule = [x for x in plan["schedule"] if x["batch_size"] == size]
        for repeat in range(2):
            assert sorted(x["case_id"] for x in schedule if x["repeat"] == repeat) == ["lr", "raw"]
    for block in result["blocks"]:
        raw = json.loads((output / block["file"]).read_bytes())
        assert len(raw["wall_ns"]) == len(raw["process_cpu_ns"]) == 3
        assert all(value >= 0 for value in raw["wall_ns"] + raw["process_cpu_ns"])
    second = run(real_bundle, tmp_path / "same-plan")
    assert second["schedule"] == result["schedule"]


def test_encoder_transforms_once_and_predictor_routing_is_shared(
    real_bundle, context, tmp_path, monkeypatch
):
    actual = load_bundle(real_bundle)
    transformations, calls = [], []

    class Encoder:
        def transform(self, features):
            transformations.append(len(features))
            return actual.encoder.transform(features)

    class Bundle:
        encoder = Encoder()
        bundle_id = actual.bundle_id

        def predict_encoded(self, matrix, *, predictor):
            calls.append((matrix.shape, predictor))
            return actual.predict_encoded(matrix, predictor=predictor)

    monkeypatch.setattr(component, "load_bundle", lambda _path: Bundle())
    run(real_bundle, tmp_path / "result")
    assert transformations == [4]
    assert {shape[0] for shape, _predictor in calls} == {1, 2}
    assert {predictor for _shape, predictor in calls} == {"xgboost_raw", "logistic_regression"}
    assert len(calls) == 32  # measured calls plus excluded warm-ups


@pytest.mark.parametrize(
    "kwargs",
    [
        {"seed": True},
        {"repeats": 0},
        {"calls_per_case": 0},
        {"warmup_calls": -1},
        {"batch_sizes": (True,)},
        {"batch_sizes": (1, 1)},
        {"batch_sizes": (5,)},
        {"cpu_id": True},
        {"repeats": 20, "calls_per_case": 10000, "warmup_calls": 1000, "batch_sizes": (1, 2, 4)},
    ],
)
def test_bad_controls_do_not_create_an_output(real_bundle, context, tmp_path, kwargs):
    settings = {"repeats": 1, "calls_per_case": 1, "warmup_calls": 0, "batch_sizes": (1,)}
    settings.update(kwargs)
    output = tmp_path / "invalid"
    with pytest.raises((TypeError, ValueError)):
        component.benchmark_calibration_bundles({"case": real_bundle}, rows(), output, **settings)
    assert not output.exists()
    assert context.assignments == []


def test_existing_output_and_output_inside_bundle_are_rejected(real_bundle, context, tmp_path):
    target = tmp_path / "existing"
    target.mkdir()
    (target / "keep").write_text("unchanged")
    with pytest.raises(FileExistsError):
        run(real_bundle, target)
    assert (target / "keep").read_text() == "unchanged"
    with pytest.raises(ValueError, match="bundle"):
        run(real_bundle, real_bundle / "forbidden-output")
    assert not (real_bundle / "forbidden-output").exists()


def test_incompatible_encoder_bytes_fail_before_timing(real_bundle, context, tmp_path):
    altered = tmp_path / "altered"
    shutil.copytree(real_bundle, altered)
    encoder = altered / "encoder.json"
    encoder.write_bytes(encoder.read_bytes() + b" ")
    manifest = json.loads((altered / "manifest.json").read_bytes())
    manifest["files"]["encoder.json"] = file_sha256(encoder)
    (altered / "manifest.json").write_bytes(canonical_json(manifest))
    output = tmp_path / "result"
    with pytest.raises(ValueError, match="shared|common"):
        component.benchmark_calibration_bundles(
            {"one": real_bundle, "two": altered},
            rows(),
            output,
            repeats=1,
            calls_per_case=1,
            warmup_calls=0,
            batch_sizes=(1,),
        )
    assert (output / "failure.json").exists()
    assert not (output / "report.json").exists()


def test_primary_error_survives_restore_failure(real_bundle, context, tmp_path, monkeypatch):
    primary = KeyboardInterrupt("original inference interruption")
    actual = load_bundle(real_bundle)

    class Broken:
        encoder, bundle_id = actual.encoder, actual.bundle_id

        def predict_encoded(self, *_args, **_kwargs):
            context.fail_restore = True
            raise primary

    monkeypatch.setattr(component, "load_bundle", lambda _path: Broken())
    output = tmp_path / "result"
    with pytest.raises(KeyboardInterrupt) as caught:
        run(real_bundle, output)
    assert caught.value is primary
    failed = json.loads((output / "failure.json").read_bytes())
    assert failed["error_type"] == "KeyboardInterrupt"
    assert failed["cleanup_errors"]
    assert not (output / "report.json").exists()


def test_affinity_drift_fails_without_repin(real_bundle, context, tmp_path, monkeypatch):
    actual = load_bundle(real_bundle)

    class Drifting:
        encoder, bundle_id = actual.encoder, actual.bundle_id

        def predict_encoded(self, *args, **kwargs):
            result = actual.predict_encoded(*args, **kwargs)
            context.mask = [9]
            return result

    monkeypatch.setattr(component, "load_bundle", lambda _path: Drifting())
    output = tmp_path / "result"
    with pytest.raises(RuntimeError, match="affinity|placement"):
        run(real_bundle, output)
    assert context.assignments == [[8], [8, 9]]
    assert not (output / "report.json").exists()


def test_changed_source_fails_and_restores(real_bundle, context, tmp_path, monkeypatch):
    snapshots = iter([{"sha256": "before", "files": {}}, {"sha256": "after", "files": {}}])
    monkeypatch.setattr(component, "_source_snapshot", lambda: next(snapshots))
    output = tmp_path / "result"
    with pytest.raises(RuntimeError, match="source"):
        run(real_bundle, output)
    assert context.mask == [8, 9]
    assert (output / "failure.json").exists()


def test_changed_bundle_bytes_fail_without_publishing_success(
    real_bundle, context, tmp_path, monkeypatch
):
    local = tmp_path / "local-bundle"
    shutil.copytree(real_bundle, local)
    actual = load_bundle(local)

    class Mutating:
        encoder, bundle_id = actual.encoder, actual.bundle_id

        def predict_encoded(self, *args, **kwargs):
            path = local / "calibrator.json"
            path.write_bytes(path.read_bytes() + b" ")
            return actual.predict_encoded(*args, **kwargs)

    monkeypatch.setattr(component, "load_bundle", lambda _path: Mutating())
    output = tmp_path / "result"
    with pytest.raises(RuntimeError, match="bundle changed"):
        run(local, output)
    assert context.mask == [8, 9]
    assert not (output / "report.json").exists()


def test_publication_failure_is_retained_after_affinity_restoration(
    real_bundle, context, tmp_path, monkeypatch
):
    actual_write = component.write_json
    primary = OSError("report publication failed")

    def broken_report(path, payload):
        if path.name in ("report.json", "report.pending.json"):
            raise primary
        actual_write(path, payload)

    monkeypatch.setattr(component, "write_json", broken_report)
    output = tmp_path / "result"
    with pytest.raises(OSError) as caught:
        run(real_bundle, output)
    assert caught.value is primary
    assert context.mask == [8, 9]
    assert (output / "failure.json").exists()
    assert not (output / "report.json").exists()


def test_missing_thread_setting_rejects_before_work(real_bundle, context, tmp_path, monkeypatch):
    monkeypatch.delenv("OMP_NUM_THREADS")
    output = tmp_path / "result"
    with pytest.raises(ValueError, match="thread environment"):
        run(real_bundle, output)
    assert not output.exists()
    assert context.assignments == []


def test_cpu_outside_inherited_allowance_is_never_assigned(real_bundle, context, tmp_path):
    context.mask = [9]
    output = tmp_path / "result"
    with pytest.raises(ValueError, match="inherited allowance"):
        run(real_bundle, output)
    assert [8] not in context.assignments
    assert context.mask == [9]
    assert (output / "failure.json").exists()


def test_plan_edits_during_measurement_are_not_silently_resealed(
    real_bundle, context, tmp_path, monkeypatch
):
    actual = load_bundle(real_bundle)
    output = tmp_path / "result"

    class Editing:
        encoder, bundle_id = actual.encoder, actual.bundle_id

        def predict_encoded(self, *args, **kwargs):
            plan = output / "plan.json"
            plan.write_bytes(plan.read_bytes() + b" ")
            return actual.predict_encoded(*args, **kwargs)

    monkeypatch.setattr(component, "load_bundle", lambda _path: Editing())
    with pytest.raises(RuntimeError, match="plan changed"):
        run(real_bundle, output)
    assert context.mask == [8, 9]
    assert not (output / "report.json").exists()


def test_encoded_input_mutation_cannot_become_valid_component_data(
    real_bundle, context, tmp_path, monkeypatch
):
    actual = load_bundle(real_bundle)

    class Mutating:
        encoder, bundle_id = actual.encoder, actual.bundle_id

        def predict_encoded(self, matrix, **kwargs):
            result = actual.predict_encoded(matrix, **kwargs)
            matrix.data[0] += 1
            return result

    monkeypatch.setattr(component, "load_bundle", lambda _path: Mutating())
    output = tmp_path / "result"
    with pytest.raises(RuntimeError, match="encoded.*input changed"):
        run(real_bundle, output)
    assert context.mask == [8, 9]
    assert not (output / "report.json").exists()


def test_failure_logging_cannot_replace_original_inference_error(
    real_bundle, context, tmp_path, monkeypatch
):
    actual = load_bundle(real_bundle)
    primary = RuntimeError("original inference failure")

    class Broken:
        encoder, bundle_id = actual.encoder, actual.bundle_id

        def predict_encoded(self, *_args, **_kwargs):
            raise primary

    actual_write = component.write_json

    def interrupted_failure(path, payload):
        if path.name == "failure.json":
            raise KeyboardInterrupt("failure reporting interrupted")
        actual_write(path, payload)

    monkeypatch.setattr(component, "load_bundle", lambda _path: Broken())
    monkeypatch.setattr(component, "write_json", interrupted_failure)
    with pytest.raises(RuntimeError) as caught:
        run(real_bundle, tmp_path / "result")
    assert caught.value is primary
    assert context.mask == [8, 9]


@pytest.mark.parametrize("field", ["wall_ns", "process_cpu_ns"])
def test_published_observation_tampering_cannot_be_silently_summarized(
    real_bundle, context, tmp_path, monkeypatch, field
):
    actual_write = component.write_json

    def changed_observation(path, payload):
        actual_write(path, payload)
        if "blocks" in path.parts:
            changed = json.loads(path.read_bytes())
            changed[field] = changed[field][:1]
            path.write_bytes(canonical_json(changed) + b"\n")

    monkeypatch.setattr(component, "write_json", changed_observation)
    output = tmp_path / "result"
    with pytest.raises(RuntimeError, match="observation.*seal|block.*seal"):
        run(real_bundle, output)
    assert context.mask == [8, 9]
    assert (output / "failure.json").exists()
    assert not (output / "report.json").exists()


@pytest.mark.parametrize("field", ["wall_ns", "process_cpu_ns", "case_id", "batch_size"])
def test_intended_block_shape_and_identity_require_actual_declared_calls(
    real_bundle, context, tmp_path, monkeypatch, field
):
    actual_measure = component._measure

    def malformed(*args, **kwargs):
        block = actual_measure(*args, **kwargs)
        if field in ("wall_ns", "process_cpu_ns"):
            block[field] = block[field][:1]
        elif field == "case_id":
            block[field] = "wrong-case"
        else:
            block[field] = True
        return block

    monkeypatch.setattr(component, "_measure", malformed)
    output = tmp_path / "result"
    with pytest.raises(RuntimeError, match="observation|block"):
        run(real_bundle, output)
    assert context.mask == [8, 9]
    assert not (output / "report.json").exists()


@pytest.mark.parametrize("phase", ["initial_publication", "restore", "result_publication"])
def test_original_plan_seal_survives_restore_and_publication_hooks(
    real_bundle, context, tmp_path, monkeypatch, phase
):
    output = tmp_path / "result"
    actual_write, actual_affinity = component.write_json, context.cpu_affinity

    def edit_plan():
        path = output / "plan.json"
        plan = json.loads(path.read_bytes())
        plan["config"]["calls_per_case"] = 1
        path.write_bytes(canonical_json(plan) + b"\n")

    def publication_hook(path, payload):
        actual_write(path, payload)
        if phase == "initial_publication" and path.name == "plan.json":
            edit_plan()
        if phase == "result_publication" and path.name == "report.pending.json":
            edit_plan()

    def restoration_hook(mask=None):
        result = actual_affinity(mask)
        if phase == "restore" and mask == [8, 9]:
            edit_plan()
        return result

    monkeypatch.setattr(component, "write_json", publication_hook)
    monkeypatch.setattr(context, "cpu_affinity", restoration_hook)
    with pytest.raises(RuntimeError, match="plan changed"):
        run(real_bundle, output)
    assert context.mask == [8, 9]
    assert (output / "failure.json").exists()
    assert not (output / "report.json").exists()


def _seal_test_bundle(path):
    manifest = json.loads((path / "manifest.json").read_bytes())
    manifest["files"] = {name: file_sha256(path / name) for name in manifest["files"]}
    (path / "manifest.json").write_bytes(canonical_json(manifest))


@pytest.fixture(scope="module")
def prefixes(real_bundle, tmp_path_factory):
    from ctr_platform.calibration import CalibrationMap
    from ctr_platform.model import export_prefix_bundle

    root = tmp_path_factory.mktemp("real-prefix-component")
    parent = root / "parent"
    shutil.copytree(real_bundle, parent)
    original = load_bundle(parent)
    records = fixture_splits(24)["fit"]
    matrix = original.encoder.transform([r.features for r in records])
    booster = xgb.train(
        {
            "objective": "binary:logistic",
            "max_depth": 2,
            "min_child_weight": 0.1,
            "nthread": 1,
            "seed": 7,
        },
        xgb.DMatrix(matrix, label=np.array([r.label for r in records])),
        num_boost_round=4,
    )
    booster.save_model(parent / "xgboost.ubj")
    _seal_test_bundle(parent)
    coefficients = original.coefficients.copy()
    coefficients[0] += 0.125
    cases = {}
    for rounds in (1, 4):
        for method in ("raw", "sigmoid"):
            name = f"prefix{rounds:03d}_{method}"
            path = root / name
            calibration = (
                CalibrationMap("raw") if method == "raw" else CalibrationMap("sigmoid", (1.0, 0.0))
            )
            export_prefix_bundle(
                parent,
                rounds,
                calibration,
                coefficients,
                original.intercept + 0.2,
                path,
                {"source": "synthetic correctness fixture", "lr_selection_sha256": "a" * 64},
            )
            cases[name] = path
    cases["logistic_regression"] = cases["prefix004_raw"]
    return parent, cases


def _prefix_run(parent, cases, output, **kwargs):
    return component.benchmark_calibration_bundles(
        cases,
        rows(),
        output,
        prefix_parent=parent,
        predictors={"logistic_regression": "logistic_regression"},
        repeats=1,
        calls_per_case=2,
        warmup_calls=0,
        batch_sizes=(1, 2),
        **kwargs,
    )


def test_explicit_prefix_mode_accepts_genuine_slices_and_new_common_lr(prefixes, context, tmp_path):
    parent, cases = prefixes
    assert file_sha256(parent / "linear.npz") != file_sha256(cases["prefix004_raw"] / "linear.npz")
    with pytest.raises(ValueError, match="shared"):
        component.benchmark_calibration_bundles(
            cases,
            rows(),
            tmp_path / "default-rejects",
            repeats=1,
            calls_per_case=1,
            warmup_calls=0,
            batch_sizes=(1,),
        )
    result = _prefix_run(parent, cases, tmp_path / "prefix")
    assert result["status"] == "completed"
    assert result["measured_calls"] == 20
    assert result["lineage_mode"] == "verified_frozen_parent_prefixes"
    assert context.mask == [8, 9]
    plan = json.loads((tmp_path / "prefix/plan.json").read_bytes())
    assert plan["prefix_parent"]["bundle_id"] == load_bundle(parent).bundle_id
    assert plan["cases"]["prefix001_raw"]["prefix_derivation"]["prefix_rounds"] == 1


def test_prefix_mode_rejects_label_alias_to_the_wrong_map(prefixes, context, tmp_path):
    parent, cases = prefixes
    cases = {**cases, "prefix001_raw": cases["prefix001_sigmoid"]}
    with pytest.raises(ValueError, match="prefix|method|case"):
        _prefix_run(parent, cases, tmp_path / "result")


def test_prefix_mode_rejects_wrong_lr_alias(prefixes, context, tmp_path):
    parent, cases = prefixes
    cases = {**cases, "logistic_regression": cases["prefix001_raw"]}
    with pytest.raises(ValueError, match="LR|alias|parent"):
        _prefix_run(parent, cases, tmp_path / "result")


def test_prefix_mode_rejects_different_selected_lr_bytes(prefixes, context, tmp_path):
    parent, cases = prefixes
    changed = tmp_path / "changed"
    shutil.copytree(cases["prefix001_raw"], changed)
    with np.load(changed / "linear.npz", allow_pickle=False) as linear:
        coefficients, intercept = linear["coefficients"].copy(), linear["intercept"].copy()
    coefficients[0] += 1
    np.savez_compressed(changed / "linear.npz", coefficients=coefficients, intercept=intercept)
    _seal_test_bundle(changed)
    with pytest.raises(ValueError, match="shared|LR|linear"):
        _prefix_run(parent, {**cases, "prefix001_raw": changed}, tmp_path / "result")


def test_prefix_mode_rejects_replaced_tree_even_when_checksums_are_updated(
    prefixes, context, tmp_path
):
    parent, cases = prefixes
    changed = tmp_path / "wrong-tree"
    shutil.copytree(cases["prefix001_raw"], changed)
    load_bundle(parent).booster[1:2].save_model(changed / "xgboost.ubj")
    _seal_test_bundle(changed)
    with pytest.raises(ValueError, match="prefix|native|tree"):
        _prefix_run(parent, {**cases, "prefix001_raw": changed}, tmp_path / "result")


def test_prefix_mode_rejects_raw_prediction_bypass(prefixes, context, tmp_path):
    parent, cases = prefixes
    with pytest.raises(ValueError, match="predictor|route"):
        component.benchmark_calibration_bundles(
            cases,
            rows(),
            tmp_path / "result",
            prefix_parent=parent,
            predictors={
                "logistic_regression": "logistic_regression",
                "prefix001_sigmoid": "xgboost_raw",
            },
            repeats=1,
            calls_per_case=1,
            warmup_calls=0,
            batch_sizes=(1,),
        )


def test_prefix_mode_requires_complete_raw_sigmoid_pairs(prefixes, context, tmp_path):
    parent, cases = prefixes
    incomplete = {name: path for name, path in cases.items() if name != "prefix001_sigmoid"}
    with pytest.raises(ValueError, match="raw and sigmoid"):
        _prefix_run(parent, incomplete, tmp_path / "result")


def test_prefix_mode_binds_exact_parent_identity(prefixes, context, tmp_path):
    parent, cases = prefixes
    other = tmp_path / "different-parent-identity"
    shutil.copytree(parent, other)
    report = other / "report.json"
    report.write_bytes(report.read_bytes() + b" ")
    _seal_test_bundle(other)
    with pytest.raises(ValueError, match="parent|derivation"):
        _prefix_run(other, cases, tmp_path / "result")


def test_prefix_mode_rejects_actual_beta_map_despite_valid_manifest(prefixes, context, tmp_path):
    from ctr_platform.calibration import CalibrationMap

    parent, cases = prefixes
    changed = tmp_path / "unsupported-map"
    shutil.copytree(cases["prefix001_raw"], changed)
    (changed / "calibrator.json").write_bytes(
        canonical_json(CalibrationMap("beta", (1.0, 1.0, 0.0)).to_dict())
    )
    _seal_test_bundle(changed)
    with pytest.raises(ValueError, match="method|parent|calibration"):
        _prefix_run(parent, {**cases, "prefix001_raw": changed}, tmp_path / "result")


def test_prefix_parent_cannot_change_during_component(prefixes, context, tmp_path, monkeypatch):
    parent, cases = prefixes
    local_parent = tmp_path / "local-parent"
    shutil.copytree(parent, local_parent)
    real_load = component.load_bundle

    def observed_load(path):
        actual = real_load(path)
        if path == local_parent:
            return actual

        class ChangedParent:
            encoder, bundle_id = actual.encoder, actual.bundle_id

            def predict_encoded(self, *args, **kwargs):
                result = actual.predict_encoded(*args, **kwargs)
                report = local_parent / "report.json"
                report.write_bytes(report.read_bytes() + b" ")
                return result

        return ChangedParent()

    monkeypatch.setattr(component, "load_bundle", observed_load)
    output = tmp_path / "result"
    with pytest.raises(RuntimeError, match="parent changed"):
        _prefix_run(local_parent, cases, output)
    assert context.mask == [8, 9]
    assert not (output / "report.json").exists()


def test_prefix_output_cannot_be_created_inside_parent(prefixes, context):
    parent, cases = prefixes
    output = parent / "forbidden-cost-output"
    with pytest.raises(ValueError, match="bundle"):
        _prefix_run(parent, cases, output)
    assert not output.exists()


def test_loader_manifest_race_cannot_pair_old_identity_with_new_raw_seal(
    real_bundle, context, tmp_path, monkeypatch
):
    local = tmp_path / "local-bundle"
    shutil.copytree(real_bundle, local)
    actual_load = component.load_bundle

    def changed_after_load(path):
        loaded = actual_load(path)
        manifest_path = path / "manifest.json"
        changed = json.loads(manifest_path.read_bytes())
        changed["late_extra"] = "must not be trusted as loaded identity"
        manifest_path.write_bytes(canonical_json(changed))
        return loaded

    monkeypatch.setattr(component, "load_bundle", changed_after_load)
    output = tmp_path / "result"
    with pytest.raises(ValueError, match="manifest|identity"):
        run(local, output)
    assert not (output / "plan.json").exists()
    assert not (output / "report.json").exists()
    assert not (output / "blocks").exists()
    assert (output / "failure.json").exists()


@pytest.fixture(scope="module")
def independently_trained_budgets(real_bundle, tmp_path_factory):
    """Real native models; selection proof belongs to the controlled verifier."""
    from ctr_platform.model import export_calibrated_bundle

    root = tmp_path_factory.mktemp("independent-budget-family")
    fitted = root / "fit"
    candidates = {}
    parent = load_bundle(real_bundle)
    records = fixture_splits(24)["fit"]
    matrix = parent.encoder.transform([record.features for record in records])
    data = xgb.DMatrix(matrix, label=[record.label for record in records])
    for count in (25, 100, 200, 400):
        source = root / f"source-{count}"
        shutil.copytree(real_bundle, source)
        booster = xgb.train(
            {
                "objective": "binary:logistic",
                "max_depth": 1,
                "eta": count / 1000,
                "nthread": 1,
                "seed": count,
            },
            data,
            num_boost_round=count,
        )
        booster.save_model(source / "xgboost.ubj")
        manifest = json.loads((source / "manifest.json").read_bytes())
        manifest["files"]["xgboost.ubj"] = file_sha256(source / "xgboost.ubj")
        (source / "manifest.json").write_bytes(canonical_json(manifest))
        for method in ("raw", "sigmoid"):
            name = f"budget{count:03d}_{method}"
            path = fitted / "bundles" / name
            mapping = (
                CalibrationMap("raw") if method == "raw" else CalibrationMap("sigmoid", (0.9, -0.1))
            )
            export_calibrated_bundle(source, mapping, path, {"scope": "software fixture only"})
            candidates[name] = {
                "path": f"bundles/{name}",
                "predictor": "xgboost",
                "bundle_id": load_bundle(path).bundle_id,
            }
    candidates["logistic_regression"] = {
        **candidates["budget400_raw"],
        "predictor": "logistic_regression",
    }
    protocol = root / "protocol.json"
    protocol.write_bytes(canonical_json({"scope": "synthetic controlled-verifier fixture"}))
    (fitted / "selection.json").write_bytes(canonical_json({"selected": "fixture only"}))
    files = {
        p.relative_to(fitted).as_posix(): {"bytes": p.stat().st_size, "sha256": file_sha256(p)}
        for p in fitted.rglob("*")
        if p.is_file()
    }
    report = {"candidates": candidates, "files": files, "protocol_sha256": file_sha256(protocol)}
    (fitted / "fit.json").write_bytes(canonical_json(report))
    (fitted / "fit-complete.json").write_bytes(
        canonical_json({"stage_sha256": file_sha256(fitted / "fit.json")})
    )
    return root


@pytest.fixture
def budget_context(independently_trained_budgets, context, tmp_path, monkeypatch):
    root = tmp_path / "selection"
    shutil.copytree(independently_trained_budgets, root)
    fitted, protocol = root / "fit", root / "protocol.json"
    report = json.loads((fitted / "fit.json").read_bytes())
    verified = Mock(return_value=({}, {}, report, file_sha256(fitted / "fit.json"), {}, {}))
    monkeypatch.setitem(
        sys.modules, "ctr_platform.budget_study", SimpleNamespace(_verify_fit=verified)
    )
    return SimpleNamespace(
        root=root,
        fitted=fitted,
        protocol=protocol,
        report=report,
        verified=verified,
        paths={name: fitted / entry["path"] for name, entry in report["candidates"].items()},
        predictors={name: entry["predictor"] for name, entry in report["candidates"].items()},
        process=context,
    )


def _budget_run(setup, output, *, paths=None, **kwargs):
    options = {
        "predictors": setup.predictors,
        "budget_fit": (setup.protocol, setup.fitted),
        "repeats": 1,
        "calls_per_case": 1,
        "warmup_calls": 0,
        "batch_sizes": (1,),
    }
    options.update(kwargs)
    return component.benchmark_calibration_bundles(
        setup.paths if paths is None else paths, rows(), output, **options
    )


def test_independent_budget_mode_delegates_selection_proof_and_preserves_nine_routes(
    budget_context, tmp_path
):
    setup = budget_context
    result = _budget_run(setup, tmp_path / "cost")
    assert setup.verified.call_count == 2
    setup.verified.assert_any_call(setup.protocol.resolve(), setup.fitted.resolve())
    setup.verified.assert_called_with(
        setup.protocol.resolve(), setup.fitted.resolve(), load_assets=False
    )
    assert result["lineage_mode"] == "independent_budget_selection"
    assert result["measured_calls"] == 9
    assert result["budget_fit"]["fit_sha256"] == file_sha256(setup.fitted / "fit.json")
    assert len({entry["files"]["xgboost.ubj"] for entry in result["cases"].values()}) == 4
    assert setup.process.assignments == [[8], [8, 9]]
    assert (
        result["cases"]["logistic_regression"]["bundle_id"]
        == result["cases"]["budget400_raw"]["bundle_id"]
    )


@pytest.mark.parametrize("mismatch", ["missing", "path", "predictor", "identity"])
def test_independent_budget_mode_rejects_family_mismatches_before_timing(
    budget_context, tmp_path, mismatch
):
    setup = budget_context
    paths, predictors = dict(setup.paths), dict(setup.predictors)
    if mismatch == "missing":
        del paths["budget025_raw"]
        del predictors["budget025_raw"]
    elif mismatch == "path":
        alternative = tmp_path / "alternate"
        shutil.copytree(paths["budget025_raw"], alternative)
        paths["budget025_raw"] = alternative
    elif mismatch == "predictor":
        predictors["budget025_sigmoid"] = "xgboost_raw"
    else:
        setup.report["candidates"]["budget025_raw"]["bundle_id"] = "a" * 64
    output = tmp_path / "cost"
    with pytest.raises(ValueError, match="budget|candidate|identity|family"):
        _budget_run(setup, output, paths=paths, predictors=predictors)
    assert not (output / "blocks").exists()
    assert setup.process.assignments == []


def test_independent_budget_selection_failure_prevents_timing(budget_context, tmp_path):
    setup = budget_context
    setup.verified.side_effect = ValueError("budget selection receipt invalid")
    output = tmp_path / "cost"
    with pytest.raises(ValueError, match="selection"):
        _budget_run(setup, output)
    assert not (output / "blocks").exists()
    assert setup.process.assignments == []


def test_budget_and_prefix_modes_are_exclusive_before_creating_output(
    budget_context, tmp_path, real_bundle
):
    output = tmp_path / "cost"
    with pytest.raises(ValueError, match="exclusive"):
        _budget_run(budget_context, output, prefix_parent=real_bundle)
    assert not output.exists()
    budget_context.verified.assert_not_called()


def test_budget_fit_output_and_invalid_mode_shape_are_protected(budget_context):
    setup = budget_context
    output = setup.fitted / "cost"
    with pytest.raises(ValueError, match="bundle|generation|fit"):
        _budget_run(setup, output)
    assert not output.exists()
    for invalid in ([], (), (setup.protocol,), (setup.protocol, setup.fitted, setup.root)):
        with pytest.raises((ValueError, TypeError), match="budget|tuple"):
            _budget_run(setup, output, budget_fit=invalid)
    assert not output.exists()


def test_budget_completion_receipt_cannot_be_rebound_during_verification(budget_context, tmp_path):
    setup = budget_context
    returned = setup.verified.return_value

    def mutate(*_args):
        path = setup.fitted / "fit-complete.json"
        path.write_bytes(path.read_bytes() + b" ")
        return returned

    setup.verified.side_effect = mutate
    output = tmp_path / "cost"
    with pytest.raises(ValueError, match="budget|selection|seal"):
        _budget_run(setup, output)
    assert not (output / "blocks").exists()


@pytest.mark.parametrize("when", ["timing", "publication"])
def test_budget_receipt_changes_fail_with_restored_affinity(
    budget_context, tmp_path, monkeypatch, when
):
    setup = budget_context
    path = setup.fitted / "selection.json"
    operation = component._measure if when == "timing" else component._summarize

    def mutate(*args, **kwargs):
        result = operation(*args, **kwargs)
        path.write_bytes(path.read_bytes() + b" ")
        return result

    monkeypatch.setattr(component, "_measure" if when == "timing" else "_summarize", mutate)
    output = tmp_path / "cost"
    with pytest.raises(RuntimeError, match="budget|selection|seal"):
        _budget_run(setup, output)
    assert setup.process.mask == [8, 9]
    assert (output / "failure.json").exists()
    assert not (output / "report.json").exists()


@pytest.mark.parametrize("name", ["encoder.json", "linear.npz"])
def test_budget_mode_keeps_exact_shared_encoder_and_lr_contract(budget_context, tmp_path, name):
    setup = budget_context
    bundle = setup.paths["budget025_raw"]
    path = bundle / name
    path.write_bytes(path.read_bytes() + b" ")
    manifest = json.loads((bundle / "manifest.json").read_bytes())
    manifest["files"][name] = file_sha256(path)
    (bundle / "manifest.json").write_bytes(canonical_json(manifest))
    output = tmp_path / "cost"
    with pytest.raises(ValueError, match="shared"):
        _budget_run(setup, output)
    setup.verified.assert_not_called()
    assert not (output / "blocks").exists()


def test_budget_receipt_change_during_affinity_restore_blocks_publication(
    budget_context, tmp_path, monkeypatch
):
    setup = budget_context
    original = setup.process.cpu_affinity

    def mutate_on_restore(mask=None):
        result = original(mask)
        if mask == [8, 9]:
            path = setup.fitted / "selection.json"
            path.write_bytes(path.read_bytes() + b" ")
        return result

    monkeypatch.setattr(setup.process, "cpu_affinity", mutate_on_restore)
    output = tmp_path / "cost"
    with pytest.raises(RuntimeError, match="budget|selection|seal"):
        _budget_run(setup, output)
    assert setup.process.mask == [8, 9]
    assert not (output / "report.json").exists()


def test_budget_rechecks_complete_inventory_before_publication(
    budget_context, tmp_path, monkeypatch
):
    setup = budget_context
    returned = setup.verified.return_value
    extra = setup.fitted / "trials" / "unexpected.json"

    def verify(_protocol, _fitted, *, load_assets=True):
        if extra.exists():
            raise ValueError("budget selection inventory contains an unexpected trial")
        return returned

    setup.verified.side_effect = verify
    original = component._summarize

    def append_trial(*args, **kwargs):
        result = original(*args, **kwargs)
        extra.parent.mkdir()
        extra.write_bytes(canonical_json({"unplanned": True}))
        return result

    monkeypatch.setattr(component, "_summarize", append_trial)
    output = tmp_path / "cost"
    with pytest.raises(ValueError, match="unexpected trial"):
        _budget_run(setup, output)
    assert setup.verified.call_count == 2
    assert setup.process.mask == [8, 9]
    assert (output / "failure.json").exists()
    assert not (output / "report.json").exists()
