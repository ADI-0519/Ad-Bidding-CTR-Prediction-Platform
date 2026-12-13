"""Shared byte-level artifact encoding and fingerprints."""

import hashlib
import json
from pathlib import Path


def canonical_json(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def seal_artifact_inventory(
    directory: Path,
    expected: set[str],
    roots: tuple[str, ...],
    *,
    label: str = "artifact",
) -> dict[str, dict[str, int | str]]:
    """Seal exactly the declared files under the selected generation roots.

    Roots can be subdirectories or individual files. Other stage receipts at the
    generation root are outside this inventory; callers own their separate seals.
    """
    resolved_root = directory.resolve()
    actual = set()
    for name in roots:
        path = directory / name
        if not path.resolve().is_relative_to(resolved_root):
            raise ValueError(f"{label} path escapes its generation")
        files = (path,) if path.is_file() else path.rglob("*")
        actual.update(item.relative_to(directory).as_posix() for item in files if item.is_file())
    if actual != expected:
        raise ValueError(f"{label} inventory mismatch")

    seals = {}
    for relative in sorted(expected):
        path = directory / relative
        if not path.resolve().is_relative_to(resolved_root):
            raise ValueError(f"{label} path escapes its generation")
        seals[relative] = {"bytes": path.stat().st_size, "sha256": file_sha256(path)}
    return seals


def write_json(path: Path, payload: object) -> None:
    """Create a small experiment artifact without replacing an earlier result."""
    content = canonical_json(payload) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(content)
