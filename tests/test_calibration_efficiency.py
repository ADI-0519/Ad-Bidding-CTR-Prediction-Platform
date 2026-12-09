"""Tiny component correctness fixtures, never performance or research evidence."""

import json
import shutil
from types import SimpleNamespace

import pytest

import ctr_platform.calibration_efficiency as component
from ctr_platform.artifacts import canonical_json, file_sha256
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
