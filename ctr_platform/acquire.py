"""Reproducible bounded acquisition of four official Criteo day shards (spec 005)."""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen

import pyarrow.parquet as pq

from ctr_platform.artifacts import file_sha256

REVISION = "e11d69ae913b16cdd7387706a2133def0fdc6ced"
SOURCE = "https://huggingface.co/datasets/criteo/CriteoClickLogs"
LICENSE = "cc-by-nc-sa-4.0"
_SUFFIX = "-99c339d5-fbac-4110-9dcf-75453a61a5c1.c000.snappy.parquet"
NUMERIC_COLUMNS = tuple(f"integer_feature_{n}" for n in range(1, 14))
CATEGORICAL_COLUMNS = tuple(f"categorical_feature_{n}" for n in range(1, 27))
SOURCE_COLUMNS = ("label",) + NUMERIC_COLUMNS + CATEGORICAL_COLUMNS


@dataclass(frozen=True)
class Shard:
    day: str
    path: str
    size: int
    sha256: str

    @property
    def url(self) -> str:
        return f"{SOURCE}/resolve/{REVISION}/{self.path}"


SHARDS = (
    Shard(
        "2015-02-15",
        "data/day=2015-02-15/part-00079" + _SUFFIX,
        47872279,
        "d0733ed6b4925d0dceadca865e50cfefbccfe8c2f2e5a2d49166aa6368e2435d",
    ),
    Shard(
        "2015-02-16",
        "data/day=2015-02-16/part-00053" + _SUFFIX,
        48854809,
        "a67ff2f8a2ca75a17ac37f15b0aa0769959c610e4096072285c9a30f39adf689",
    ),
    Shard(
        "2015-02-17",
        "data/day=2015-02-17/part-00029" + _SUFFIX,
        48112716,
        "bc664b2f5a6c1bbe829338d91cf5c3e5e62dbe668413b53472966dc3dc92dadf",
    ),
    Shard(
        "2015-02-18",
        "data/day=2015-02-18/part-00017" + _SUFFIX,
        44184482,
        "293881ec014e76840f4a32e637b22755703cef633a7e2cdaa72caaedb8c738d9",
    ),
)


def _verify(path: Path, shard: Shard) -> None:
    if not path.is_file() or path.stat().st_size != shard.size or file_sha256(path) != shard.sha256:
        raise ValueError(f"Source integrity failure: {shard.path}")


def _cache_path(cache: Path, shard: Shard) -> Path:
    return cache / f"{shard.day}-{Path(shard.path).name}"


def _cached_shard(cache: Path, shard: Shard) -> Path:
    target = _cache_path(cache, shard)
    if target.exists():
        _verify(target, shard)
        return target
    partial = target.with_suffix(target.suffix + ".partial")
    try:
        with urlopen(shard.url, timeout=60) as response, partial.open("wb") as output:
            size = 0
            while block := response.read(1024 * 1024):
                size += len(block)
                if size > shard.size:
                    raise ValueError(f"Source integrity failure: oversized {shard.path}")
                output.write(block)
        _verify(partial, shard)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def _canonical_record(row: dict, shard: Shard, row_number: int) -> dict:
    label = row["label"]
    if type(label) is not int or label not in (0, 1):
        raise ValueError(f"Invalid binary label in {shard.path}, row {row_number}")
    features = {}
    for number, column in enumerate(NUMERIC_COLUMNS, 1):
        value = row[column]
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError(f"Invalid numeric feature {column}")
        features[f"I{number}"] = value
    for number, column in enumerate(CATEGORICAL_COLUMNS, 1):
        value = row[column]
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Invalid categorical feature {column}")
        features[f"C{number}"] = value
    return {
        "event_id": f"criteo/{shard.day}/{Path(shard.path).name}/{row_number}",
        "event_time": f"{shard.day}T00:00:00Z",
        "label": label,
        "features": features,
    }


def acquire_criteo(output_dir: Path, rows_per_day: int = 10000) -> Path:
    """Download pinned shards and export a day-separated convenience pilot sample.

    This performs approximately 180 MiB of network I/O on an empty cache. Raw
    files are never committed; every reuse checks the pinned length and SHA256.
    Within-day order and actual request arrival times are unknown. One caller
    owns an output directory; concurrent acquisition into it is unsupported.
    Completed generations are immutable and require matching data/provenance.
    """
    if type(rows_per_day) is not int:
        raise TypeError("rows_per_day must be an integer")
    if rows_per_day <= 0:
        raise ValueError("rows_per_day must be positive")
    output_dir = Path(output_dir)
    cache = output_dir / "raw"
    cache.mkdir(parents=True, exist_ok=True)
    target = output_dir / "records.jsonl"
    metadata = output_dir / "provenance.json"
    if target.exists() != metadata.exists():
        raise ValueError(
            "Incomplete acquisition generation: records and provenance must both exist"
        )
    if target.exists():
        existing = json.loads(metadata.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            raise ValueError("Invalid acquisition provenance")
        if existing.get("revision") != REVISION or existing.get("rows_per_day") != rows_per_day:
            raise FileExistsError("Acquisition configuration differs; use a new output directory")
        if file_sha256(target) != existing.get("canonical_sha256"):
            raise ValueError("Canonical data integrity failure: provenance checksum mismatch")
        for shard in SHARDS:
            _verify(_cache_path(cache, shard), shard)
        return target
    temporary = target.with_suffix(".jsonl.partial")
    metadata_temp = metadata.with_suffix(".json.partial")
    source_records = []
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as output:
            for shard in SHARDS:
                raw = _cached_shard(cache, shard)
                parquet = pq.ParquetFile(raw)
                source_rows = parquet.metadata.num_rows
                missing = set(SOURCE_COLUMNS) - set(parquet.schema_arrow.names)
                if missing:
                    raise ValueError(f"Missing source columns: {sorted(missing)}")
                count = 0
                for batch in parquet.iter_batches(
                    batch_size=min(rows_per_day, 10000), columns=list(SOURCE_COLUMNS)
                ):
                    for row in batch.to_pylist():
                        record = _canonical_record(row, shard, count)
                        output.write(json.dumps(record, sort_keys=True, allow_nan=False) + "\n")
                        count += 1
                        if count == rows_per_day:
                            break
                    if count == rows_per_day:
                        break
                parquet.close()
                if count != rows_per_day:
                    raise ValueError(f"Insufficient rows in {shard.path}: {count}")
                source_records.append(
                    {
                        "day": shard.day,
                        "path": shard.path,
                        "url": shard.url,
                        "bytes": shard.size,
                        "sha256": shard.sha256,
                        "selected_rows": count,
                        "source_rows": source_rows,
                    }
                )
        provenance = {
            "source": SOURCE,
            "revision": REVISION,
            "license": LICENSE,
            "source_description": "https://ailab.criteo.com/download-criteo-1tb-click-logs-dataset/",
            "selection": "First N rows of one named shard per day; label-independent convenience sample, not representative daily sampling",
            "rows_per_day": rows_per_day,
            "total_rows": rows_per_day * len(SHARDS),
            "date_semantics": "Dates are labels in the author's Hive partition paths, not independently verified original calendar timestamps",
            "time_resolution": "day",
            "event_time_semantics": "Partition midnight UTC; within-day chronology and actual arrival times unknown",
            "feature_mapping": {
                **{f"I{n}": column for n, column in enumerate(NUMERIC_COLUMNS, 1)},
                **{f"C{n}": column for n, column in enumerate(CATEGORICAL_COLUMNS, 1)},
            },
            "shards": source_records,
            "canonical_sha256": file_sha256(temporary),
            "caveats": [
                "Class-dependent original subsampling; calibration concerns sampled domain",
                "Undisclosed feature semantics; bidding economics are synthetic",
                "Tiny pilot sample is not full-dataset quality evidence",
            ],
        }
        metadata_temp.write_text(
            json.dumps(provenance, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        temporary.replace(target)
        # Metadata is the completion seal, not a claim of a two-file transaction.
        metadata_temp.replace(metadata)
    finally:
        temporary.unlink(missing_ok=True)
        metadata_temp.unlink(missing_ok=True)
    return target
