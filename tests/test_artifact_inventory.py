"""Exact inventory seals must detect missing, extra and redirected study files."""

import hashlib
from pathlib import Path

import pytest

from ctr_platform.artifacts import seal_artifact_inventory


@pytest.fixture
def inventory(tmp_path):
    content = {
        "bundles/raw/model.ubj": b"native-model",
        "trials/fit.json": b'{"status":"completed"}\n',
        "reference.json": b'{"selected":1}\n',
    }
    for relative, payload in content.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    return tmp_path, content, ("bundles", "trials", "reference.json")


def test_inventory_seals_nested_and_root_files_without_including_stage_receipts(inventory):
    directory, content, roots = inventory
    (directory / "fit-complete.json").write_bytes(b"separately sealed stage receipt")

    seals = seal_artifact_inventory(directory, set(content), roots)

    assert list(seals) == sorted(content)
    assert seals == {
        name: {"bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
        for name, payload in content.items()
    }


@pytest.mark.parametrize(
    ("relative", "extra"),
    [
        ("bundles/raw/extra.ubj", True),
        ("trials/unplanned.json", True),
        ("bundles/raw/model.ubj", False),
        ("reference.json", False),
    ],
)
def test_inventory_rejects_added_or_missing_files(inventory, relative, extra):
    directory, content, roots = inventory
    path = directory / relative
    if extra:
        path.write_bytes(b"unexpected")
    else:
        path.unlink()

    with pytest.raises(ValueError, match="study artifact inventory mismatch"):
        seal_artifact_inventory(directory, set(content), roots, label="study artifact")


def test_inventory_detects_same_size_content_change(inventory):
    directory, content, roots = inventory
    before = seal_artifact_inventory(directory, set(content), roots)
    relative = "bundles/raw/model.ubj"
    (directory / relative).write_bytes(b"changed-data")

    after = seal_artifact_inventory(directory, set(content), roots)

    assert after[relative]["bytes"] == before[relative]["bytes"]
    assert after[relative]["sha256"] != before[relative]["sha256"]


def test_inventory_rejects_escape_before_hashing_external_content(tmp_path, monkeypatch):
    directory = tmp_path / "generation"
    directory.mkdir()
    (tmp_path / "outside.bin").write_bytes(b"not study evidence")

    def unexpected_hash(_path):
        pytest.fail("external content must not be hashed")

    monkeypatch.setattr("ctr_platform.artifacts.file_sha256", unexpected_hash)
    with pytest.raises(ValueError, match="escapes its generation"):
        seal_artifact_inventory(directory, {"../outside.bin"}, ("../outside.bin",))


def test_inventory_rejects_external_root_before_walking_it(tmp_path, monkeypatch):
    directory = tmp_path / "generation"
    directory.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "result.json").write_bytes(b"external receipt")

    def unexpected_walk(_path, _pattern):
        pytest.fail("external directories must not be walked")

    monkeypatch.setattr(Path, "rglob", unexpected_walk)
    with pytest.raises(ValueError, match="escapes its generation"):
        seal_artifact_inventory(directory, {"../outside/result.json"}, ("../outside",))
