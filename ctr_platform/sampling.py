"""Bounded, label-independent sampling of predeclared official Criteo shards."""

import json
import platform
import random
import re
from bisect import bisect_left
from datetime import date
from hashlib import sha256
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ctr_platform.acquire import (
    REVISION,
    SOURCE,
    SOURCE_COLUMNS,
    Shard,
    _cache_path,
    _cached_shard,
    _canonical_record,
    _verify,
)
from ctr_platform.artifacts import canonical_json, file_sha256, write_json

SAMPLER_VERSION = "python-random-sample-sorted-v1"
_PATH = re.compile(
    r"data/day=([0-9]{4}-[0-9]{2}-[0-9]{2})/part-[0-9]{5}-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.c000\.snappy\.parquet"
)


def _integer(value, name: str, minimum: int = 1) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _digest(value, name: str) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError(f"{name} must be a lowercase SHA256")
    return value


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate manifest/provenance JSON key")
        result[name] = value
    return result


def _json(raw: bytes) -> dict:
    payload = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(payload, dict):
        raise ValueError("manifest/provenance must be an object")
    # Unused training fields are retained as metadata, never executed; they must
    # still be finite JSON before any data access or completion-seal publication.
    canonical_json(payload)
    return payload


def _manifest(path: Path, budget: int) -> tuple[dict, str, list[tuple[Shard, str, int]]]:
    _integer(budget, "source byte budget")
    if path.stat().st_size > 1_048_576:
        raise ValueError("manifest exceeds the 1 MiB metadata bound")
    raw = path.read_bytes()
    manifest = _json(raw)
    if type(manifest.get("protocol_version")) is not int or manifest["protocol_version"] != 1:
        raise ValueError("unsupported sampling manifest version")
    if manifest.get("source") != SOURCE or manifest.get("revision") != REVISION:
        raise ValueError("sampling source/revision differs from the pinned adapter")
    _integer(manifest.get("seed"), "manifest seed", 0)
    declared_bytes = _integer(manifest.get("selected_source_bytes"), "declared source bytes")
    declared_rows = _integer(manifest.get("intended_rows"), "declared rows")
    if declared_bytes > budget or declared_rows > 2_000_000:
        raise ValueError("sampling source/row budget exceeded")
    days = manifest.get("selection")
    if not isinstance(days, list) or not 1 <= len(days) <= 24:
        raise ValueError("selection requires 1-24 chronological days")
    selected, seen, previous = [], set(), None
    for day in days:
        label = day.get("day") if isinstance(day, dict) else None
        if not isinstance(label, str):
            raise ValueError("source day must be an ISO date label")
        stamp = date.fromisoformat(label)
        if label != stamp.isoformat() or (previous is not None and stamp <= previous):
            raise ValueError("source days must be unique and chronological")
        previous = stamp
        shards = day.get("shards")
        if not isinstance(shards, list) or not 1 <= len(shards) <= 256:
            raise ValueError("each day requires a bounded nonempty shard list")
        if _integer(day.get("candidate_shards"), "candidate shard count") < len(shards):
            raise ValueError("selected shards exceed declared candidates")
        _digest(day.get("listing_sha256"), "listing hash")
        expected_listing = f"https://huggingface.co/api/datasets/criteo/CriteoClickLogs/tree/{REVISION}/data/day={label}?limit=1000"
        if day.get("listing_url") != expected_listing:
            raise ValueError("source listing URL differs from its pinned day")
        for item in shards:
            if not isinstance(item, dict):
                raise ValueError("source shard metadata must be an object")
            source_path = item.get("path")
            match = _PATH.fullmatch(source_path) if isinstance(source_path, str) else None
            if match is None or match[1] != label or source_path in seen:
                raise ValueError("unsafe, duplicate or day-mismatched source path")
            seen.add(source_path)
            shard = Shard(
                label,
                source_path,
                _integer(item.get("bytes"), "shard bytes"),
                _digest(item.get("sha256"), "source hash"),
            )
            selected.append(
                (
                    shard,
                    _digest(item.get("row_seed_sha256"), "row seed"),
                    _integer(item.get("rows_to_select"), "selected rows"),
                )
            )
    if (
        sum(shard.size for shard, _, _ in selected) != declared_bytes
        or sum(n for _, _, n in selected) != declared_rows
    ):
        raise ValueError("manifest byte/row totals differ from selected shards")
    return manifest, sha256(raw).hexdigest(), selected


def _indices(raw: Path, seed: str, count: int) -> tuple[list[int], int]:
    with pq.ParquetFile(raw) as parquet:
        if not set(SOURCE_COLUMNS) <= set(parquet.schema_arrow.names):
            raise ValueError("source schema is missing canonical Criteo columns")
        total = parquet.metadata.num_rows
    if total < count:
        raise ValueError("insufficient source rows; the named shard cannot be replaced")
    return sorted(random.Random(int(seed, 16)).sample(range(total), count)), total


def _index_record(shard: Shard, seed: str, indices: list[int], source_rows: int) -> dict:
    return {
        "day": shard.day,
        "path": shard.path,
        "bytes": shard.size,
        "sha256": shard.sha256,
        "row_seed_sha256": seed,
        "selected_rows": len(indices),
        "source_rows": source_rows,
        "selected_indices_sha256": sha256(canonical_json(indices)).hexdigest(),
    }


def sample_manifest(
    manifest_path: Path, output_dir: Path, *, max_source_bytes: int = 1_000_000_000
) -> Path:
    """Acquire only when explicitly called; tests never call a public data URL.

    One caller owns each generation. Complete reuse verifies raw cache and the
    completion seal; incomplete generations require a fresh output directory.
    """
    manifest, manifest_hash, selected = _manifest(Path(manifest_path), max_source_bytes)
    output = Path(output_dir)
    target, seal = output / "records.jsonl", output / "provenance.json"
    cache = output / "raw"
    if output.exists():
        if not target.is_file() or not seal.is_file():
            raise ValueError("incomplete sampling generation; use a new output directory")
        old = _json(seal.read_bytes())
        if old.get("manifest_sha256") != manifest_hash or old.get("manifest") != manifest:
            raise FileExistsError("sampling manifest changed; use a new output directory")
        if old.get("sampler_version") != SAMPLER_VERSION or file_sha256(target) != old.get(
            "canonical_sha256"
        ):
            raise ValueError("sampling output integrity failure")
        verified = []
        for shard, seed, count in selected:
            raw = _cache_path(cache, shard)
            _verify(raw, shard)
            indices, total = _indices(raw, seed, count)
            verified.append(_index_record(shard, seed, indices, total))
        if old.get("shards") != verified or old.get("total_rows") != manifest["intended_rows"]:
            raise ValueError("sampling provenance integrity failure")
        return target
    output.mkdir(parents=True, exist_ok=False)
    cache.mkdir()
    temporary = output / "records.jsonl.partial"
    sources, written = [], 0
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as sink:
            for shard, seed, count in selected:
                raw = _cached_shard(cache, shard)
                indices, total = _indices(raw, seed, count)
                base = cursor = 0
                with pq.ParquetFile(raw) as parquet:
                    for batch in parquet.iter_batches(
                        batch_size=65536, columns=list(SOURCE_COLUMNS)
                    ):
                        end = base + batch.num_rows
                        stop = bisect_left(indices, end, lo=cursor)
                        chosen = indices[cursor:stop]
                        if chosen:
                            local = pa.array([index - base for index in chosen], type=pa.int64())
                            # Convert selected rows only; never materialise all
                            # unselected rows as Python dictionaries.
                            for index, row in zip(
                                chosen, batch.take(local).to_pylist(), strict=True
                            ):
                                sink.write(
                                    json.dumps(
                                        _canonical_record(row, shard, index),
                                        sort_keys=True,
                                        allow_nan=False,
                                    )
                                    + "\n"
                                )
                                written += 1
                        base, cursor = end, stop
                        if cursor == count:
                            break
                if cursor != count:
                    raise ValueError("selected source rows could not all be read")
                sources.append(_index_record(shard, seed, indices, total))
        if written != manifest["intended_rows"]:
            raise ValueError("canonical row count differs from the frozen manifest")
        provenance = {
            "sampler_version": SAMPLER_VERSION,
            "python_version": platform.python_version(),
            "manifest_sha256": manifest_hash,
            "manifest": manifest,
            "source": SOURCE,
            "revision": REVISION,
            "license": "cc-by-nc-sa-4.0",
            "total_rows": written,
            "source_bytes": manifest["selected_source_bytes"],
            "budget_ceiling_bytes": max_source_bytes,
            "shards": sources,
            "canonical_sha256": file_sha256(temporary),
            "time_resolution": "day",
            "caveats": [
                "Uniform within named shards, not representative whole-day sampling",
                "Day labels do not prove original calendar timestamps or within-day order",
                "Original class subsampling; no population-CTR claim",
            ],
        }
        temporary.replace(target)
        write_json(seal, provenance)  # Completion seal last, never overwritten.
    finally:
        temporary.unlink(missing_ok=True)
    return target
