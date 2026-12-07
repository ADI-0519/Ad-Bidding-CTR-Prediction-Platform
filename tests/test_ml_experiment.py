"""Stage sealing and partition integrity, not research-metric fixtures."""

import contextlib
import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from ctr_platform.artifacts import canonical_json, file_sha256
from ctr_platform.ml_experiment import (
    _load_role,
    _prepared,
    evaluate_experiment,
    fit_experiment,
    prepare_experiment,
)


def prepared_input(root: Path):
    protocol = json.loads(
        (Path(__file__).resolve().parents[1] / "configs/ml-followup-protocol.json").read_bytes()
    )
    protocol["intended_rows"] = 32
    data = root / "records.jsonl"
    with data.open("wb") as output:
        for day in protocol["selection"]:
            for shard in day["shards"]:
                shard["rows_to_select"] = 2
                for index in range(2):
                    output.write(
                        canonical_json(
                            {
                                "event_id": f"criteo/{day['day']}/{Path(shard['path']).name}/{index}",
                                "event_time": day["day"] + "T00:00:00Z",
                                "label": index,
                                "features": {"site": "a" if index else "b", "count": float(index)},
                            }
                        )
                        + b"\n"
                    )
    plan = root / "protocol.json"
    plan.write_bytes(canonical_json(protocol))
    (root / "provenance.json").write_bytes(
        canonical_json(
            {
                "manifest_sha256": file_sha256(plan),
                "canonical_sha256": file_sha256(data),
                "manifest": protocol,
            }
        )
    )
    return data, plan


def test_prepare_rejects_wrong_source_seal_before_creating_output(tmp_path):
    data, plan = prepared_input(tmp_path)
    data.write_bytes(data.read_bytes() + b" \n")
    with pytest.raises(ValueError, match="checksum|integrity"):
        prepare_experiment(data, plan, tmp_path / "prepared")
    assert not (tmp_path / "prepared").exists()


def test_prepare_refuses_unsupported_shard_membership(tmp_path):
    data, plan = prepared_input(tmp_path)
    content = data.read_bytes().replace(b"criteo/", b"alienx/", 1)
    data.write_bytes(content)
    seal = json.loads((tmp_path / "provenance.json").read_bytes())
    seal["canonical_sha256"] = file_sha256(data)
    (tmp_path / "provenance.json").write_bytes(canonical_json(seal))
    with pytest.raises(ValueError, match="identity|shard"):
        prepare_experiment(data, plan, tmp_path / "prepared")


def test_preparation_seals_role_counts_without_publishing_test_outcomes(tmp_path):
    data, plan = prepared_input(tmp_path)
    path = prepare_experiment(data, plan, tmp_path / "prepared")
    manifest = json.loads(path.read_bytes())
    assert {name: item["count"] for name, item in manifest["roles"].items()} == {
        "fit": 12,
        "tune": 4,
        "calibrate": 4,
        "test": 12,
    }
    assert "positive" not in json.dumps(manifest)
    with pytest.raises(FileExistsError):
        prepare_experiment(data, plan, tmp_path / "prepared")


def test_real_selection_never_opens_holdout_and_evaluation_claim_precedes_access(
    tmp_path, monkeypatch
):
    data, plan = prepared_input(tmp_path)
    directory = tmp_path / "prepared"
    prepare_experiment(data, plan, directory)
    original = Path.open

    def guarded(path, *args, **kwargs):
        if path == directory / "test.jsonl":
            raise AssertionError("fitting accessed final data")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "open", guarded)
        seal = fit_experiment(directory, tmp_path / "development")
    assert seal["test_metrics_read"] is False
    assert len(list((tmp_path / "development/trials").glob("*.json"))) == 15
    selection = tmp_path / "development/selection.json"
    saved = selection.read_bytes()
    tampered = json.loads(saved)
    tampered["development"]["fit_prevalence"] = 0.9
    selection.write_bytes(canonical_json(tampered))
    with pytest.raises(ValueError, match="checksum"):
        evaluate_experiment(directory, tmp_path / "development", tmp_path / "rejected")
    assert not (directory / "evaluation-claim.json").exists()
    selection.write_bytes(saved)

    def claimed(path, *args, **kwargs):
        if path == directory / "test.jsonl":
            assert (directory / "evaluation-claim.json").exists()
        return original(path, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "open", claimed)
        result = evaluate_experiment(directory, tmp_path / "development", tmp_path / "evaluation")
    assert result["support"]["count"] == 12
    assert (tmp_path / "evaluation/complete.json").exists()
    with pytest.raises(FileExistsError):
        evaluate_experiment(directory, tmp_path / "development", tmp_path / "second-evaluation")


def test_manifest_mutated_during_development_cannot_be_sealed(tmp_path, monkeypatch):
    from ctr_platform import ml_experiment

    data, plan = prepared_input(tmp_path)
    directory = tmp_path / "prepared"
    prepare_experiment(data, plan, directory)
    original = ml_experiment.write_json

    def mutate(path, payload):
        if path.parent.name == "trials":
            manifest = directory / "prepared.json"
            manifest.write_bytes(manifest.read_bytes() + b" ")
        original(path, payload)

    monkeypatch.setattr(ml_experiment, "write_json", mutate)
    with pytest.raises(ValueError, match="changed"):
        fit_experiment(directory, tmp_path / "development")
    assert not (tmp_path / "development/selection.json").exists()


def test_role_mutation_between_prehash_and_parse_is_detected(tmp_path, monkeypatch):
    from ctr_platform import ml_experiment

    data, plan = prepared_input(tmp_path)
    directory = tmp_path / "prepared"
    prepare_experiment(data, plan, directory)
    manifest, _ = _prepared(directory)
    original = ml_experiment.file_sha256

    def mutate(path):
        digest = original(path)
        if path == directory / "fit.jsonl":
            path.write_bytes(path.read_bytes().replace(b'"label":0', b'"label":1', 1))
        return digest

    monkeypatch.setattr(ml_experiment, "file_sha256", mutate)
    with pytest.raises(ValueError, match="changed"):
        _load_role(directory, manifest, "fit")


def test_failed_final_read_keeps_claim_and_cannot_be_retried(tmp_path):
    data, plan = prepared_input(tmp_path)
    directory = tmp_path / "prepared"
    prepare_experiment(data, plan, directory)
    fit_experiment(directory, tmp_path / "development")
    final = directory / "test.jsonl"
    final.write_bytes(final.read_bytes() + b" \n")
    with pytest.raises(ValueError, match="checksum"):
        evaluate_experiment(directory, tmp_path / "development", tmp_path / "failed")
    assert (directory / "evaluation-claim.json").exists()
    assert json.loads((tmp_path / "failed/failure.json").read_bytes())["holdout_claim_retained"]
    with pytest.raises(FileExistsError):
        evaluate_experiment(directory, tmp_path / "development", tmp_path / "retry")


@pytest.mark.parametrize(
    "command,options,function,expected",
    [
        (
            "ml-prepare",
            ["--data", "rows", "--protocol", "plan"],
            "prepare_experiment",
            (Path("rows"), Path("plan"), Path("out")),
        ),
        ("ml-fit", ["--prepared", "parts"], "fit_experiment", (Path("parts"), Path("out"))),
        (
            "ml-evaluate",
            ["--prepared", "parts", "--development", "selected"],
            "evaluate_experiment",
            (Path("parts"), Path("selected"), Path("out")),
        ),
    ],
)
def test_ml_cli_wires_distinct_stage_inputs_without_implicit_evaluation(
    command, options, function, expected
):
    from ctr_platform.cli import main

    with patch("ctr_platform.ml_experiment." + function) as operation:
        with contextlib.redirect_stdout(io.StringIO()):
            assert main([command, *options, "--output", "out"]) == 0
        operation.assert_called_once_with(*expected)
