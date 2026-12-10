"""Matched, warmed encoded-inference component timing through the shared bundle API."""

import hashlib
import json
import os
import time
from pathlib import Path
from types import MappingProxyType

import numpy as np
import psutil

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.experiment import _runtime, _source_snapshot
from ctr_platform.model import ARTIFACT_FILES, load_bundle
from ctr_platform.study import build_schedule
from ctr_platform.study_design import SAFE_STUDY_ID

_THREAD_VARIABLES = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
_PREDICTORS = ("xgboost", "xgboost_raw", "logistic_regression")
_SHARED_FILES = ("encoder.json", "xgboost.ubj", "linear.npz")
_SCOPE = (
    "Warmed public encoded-inference API component; excludes feature transformation, "
    "cold loading, HTTP/Kafka, persistence and deadline accounting. Call wall tails are "
    "component costs, not network latency. Replication is block-balanced, not exact "
    "position/pairwise counterbalancing. CPU placement is sampled and nonexclusive, "
    "not a verified OS quota. RSS is whole-process with all bundles loaded."
)


def _integer(value, name, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"{name} must be an integer in [{lower},{upper}]")


def _encoded_sha256(matrix):
    digest = hashlib.sha256(canonical_json({"shape": matrix.shape, "dtype": str(matrix.dtype)}))
    for array in (matrix.data, matrix.indices, matrix.indptr):
        digest.update(str(array.dtype).encode())
        digest.update(array.tobytes())
    return digest.hexdigest()


def _placement(process, expected):
    observed = process.cpu_affinity()
    if observed != expected:
        raise RuntimeError(f"component affinity drift: expected {expected}, observed {observed}")
    return observed


def _verify_plan(output, expected):
    if file_sha256(output / "plan.json") != expected:
        raise RuntimeError("component plan changed after its intended seal")


def _quantiles(values):
    array = np.asarray(values, dtype=np.float64)
    return {
        "count": len(values),
        **dict(
            zip(("p50", "p95", "p99"), np.quantile(array, [0.5, 0.95, 0.99]).tolist(), strict=True)
        ),
    }


def _measure(bundle, matrix, predictor, calls):
    wall, cpu = [], []
    block_started = time.perf_counter_ns()
    block_cpu_started = time.process_time_ns()
    for _ in range(calls):
        started = time.perf_counter_ns()
        cpu_started = time.process_time_ns()
        probabilities = bundle.predict_encoded(matrix, predictor=predictor)
        cpu_finished = time.process_time_ns()
        finished = time.perf_counter_ns()
        cpu.append(cpu_finished - cpu_started)
        wall.append(finished - started)
        del probabilities
    block_cpu = time.process_time_ns() - block_cpu_started
    block_wall = time.perf_counter_ns() - block_started
    if any(value < 0 for value in wall + cpu) or block_cpu < 0 or block_wall < 0:
        raise RuntimeError("component clock moved backwards")
    return {
        "wall_ns": wall,
        "process_cpu_ns": cpu,
        "block_wall_ns": block_wall,
        "block_process_cpu_ns": block_cpu,
        "cpu_scope": "per-call API measurements plus whole-block CPU including loop/clock bookkeeping; accounting quantization can yield zero call CPU values",
    }


def _record_failure(output, primary, stage, blocks, cleanup_errors):
    try:
        write_json(
            output / "failure.json",
            {
                "status": "failed",
                "error_type": type(primary).__name__,
                "error": str(primary)[:2048],
                "stage": stage,
                "completed_blocks": [dict(block) for block in blocks],
                "cleanup_errors": cleanup_errors,
                "scope": _SCOPE,
            },
        )
    except BaseException as secondary:
        primary.add_note(f"component failure reporting also failed: {type(secondary).__name__}")


def _load_case(path, predictor):
    with (path / "manifest.json").open("rb") as stream:
        manifest_bytes = stream.read(65537)
    if len(manifest_bytes) > 65536:
        raise ValueError("component bundle manifest exceeds 64 KiB")
    manifest = json.loads(manifest_bytes)
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    bundle = load_bundle(path)
    if bundle.bundle_id != hashlib.sha256(canonical_json(manifest)).hexdigest():
        raise ValueError("bundle identity changed during setup")
    if file_sha256(path / "manifest.json") != manifest_hash:
        raise ValueError("bundle manifest changed while loading")
    return bundle, {
        "path": str(path),
        "bundle_id": bundle.bundle_id,
        "predictor": predictor,
        "files": {**manifest["files"], "manifest.json": manifest_hash},
        "declared_artifact_bytes": sum(
            (path / f).stat().st_size for f in (*ARTIFACT_FILES, "manifest.json")
        ),
        "calibrator_bytes": (path / "calibrator.json").stat().st_size,
    }


def _prefix_contract(parent_path, paths, metadata):
    from ctr_platform.model import verify_prefix_derivation

    _parent, parent = _load_case(parent_path, "xgboost")
    proofs = {name: verify_prefix_derivation(parent_path, path) for name, path in paths.items()}
    if len({proof["lr_selection_sha256"] for proof in proofs.values()}) != 1:
        raise ValueError("prefix cases do not share the new LR-selection seal")
    pairs, lr_aliases = set(), []
    for name, proof in proofs.items():
        method, rounds = proof["method"], proof["prefix_rounds"]
        if method not in ("raw", "sigmoid"):
            raise ValueError("prefix method must be actual raw or sigmoid calibration")
        if proof["parent_bundle_id"] != parent["bundle_id"]:
            raise ValueError("prefix parent identity mismatch")
        if metadata[name]["predictor"] == "logistic_regression":
            lr_aliases.append(name)
            if name != "logistic_regression" or rounds != proof["parent_rounds"] or method != "raw":
                raise ValueError("LR alias must be the full-parent raw prefix bundle")
        elif metadata[name]["predictor"] != "xgboost":
            raise ValueError("prefix predictor route cannot bypass its actual calibration map")
        else:
            if name != f"prefix{rounds:03d}_{method}" or (rounds, method) in pairs:
                raise ValueError("prefix case name/method does not match its native derivation")
            pairs.add((rounds, method))
        metadata[name]["prefix_derivation"] = proof
    if lr_aliases != ["logistic_regression"]:
        raise ValueError("prefix study requires exactly one declared LR alias")
    if any((rounds, method) not in pairs for rounds, _ in pairs for method in ("raw", "sigmoid")):
        raise ValueError("each provided prefix requires raw and sigmoid cases")
    total = proofs["logistic_regression"]["parent_rounds"]
    raw_case = f"prefix{total:03d}_raw"
    if (
        raw_case not in metadata
        or metadata[raw_case]["bundle_id"] != metadata["logistic_regression"]["bundle_id"]
    ):
        raise ValueError("LR alias identity differs from the full-parent raw case")
    return parent


def benchmark_calibration_bundles(
    bundle_paths: dict[str, Path],
    rows: list[dict],
    output: Path,
    *,
    predictors: dict[str, str] | None = None,
    prefix_parent: Path | None = None,
    seed: int = 20261209,
    repeats: int = 5,
    calls_per_case: int = 200,
    warmup_calls: int = 20,
    batch_sizes: tuple[int, ...] = (1, 64),
    cpu_id: int = 8,
) -> dict:
    """Measure fixed candidate identities; caller owns calibration-row provenance."""
    if (
        not isinstance(bundle_paths, dict)
        or not 1 <= len(bundle_paths) <= 16
        or any(
            not isinstance(name, str) or not SAFE_STUDY_ID.fullmatch(name) for name in bundle_paths
        )
    ):
        raise ValueError("component requires 1-16 unique safe case names")
    if not isinstance(rows, (list, tuple)) or not 1 <= len(rows) <= 4096:
        raise ValueError("component requires 1-4096 feature rows")
    for value, name, lower, upper in (
        (seed, "seed", 0, 2**32 - 1),
        (repeats, "repeats", 1, 20),
        (calls_per_case, "calls_per_case", 1, 10000),
        (warmup_calls, "warmup_calls", 0, 1000),
        (cpu_id, "cpu_id", 0, 1023),
    ):
        _integer(value, name, lower, upper)
    if not isinstance(batch_sizes, (tuple, list)) or not 1 <= len(batch_sizes) <= 8:
        raise ValueError("batch_sizes requires 1-8 unique sizes")
    for size in batch_sizes:
        _integer(size, "batch size", 1, min(512, len(rows)))
    if len(set(batch_sizes)) != len(batch_sizes):
        raise ValueError("batch sizes must be unique")
    total_case_calls = len(bundle_paths) * repeats * (calls_per_case + warmup_calls)
    if (
        total_case_calls * len(batch_sizes) > 500000
        or total_case_calls * sum(batch_sizes) > 20000000
    ):
        raise ValueError("component total call/encoded-row budget exceeded")
    if predictors is None:
        predictors = {}
    if (
        not isinstance(predictors, dict)
        or set(predictors) - set(bundle_paths)
        or any(value not in _PREDICTORS for value in predictors.values())
    ):
        raise ValueError("predictors must name declared cases and supported probability predictors")
    paths = {name: Path(path).resolve() for name, path in bundle_paths.items()}
    parent_path = Path(prefix_parent).resolve() if prefix_parent is not None else None
    output = Path(output).resolve()
    protected = [*paths.values(), *([parent_path] if parent_path is not None else [])]
    if any(output.is_relative_to(path) or path.is_relative_to(output) for path in protected):
        raise ValueError("component output must not be inside or contain a bundle")
    if output.exists():
        raise FileExistsError("component output already exists; no overwrite or retry")
    environment = {name: os.environ.get(name) for name in _THREAD_VARIABLES}
    if any(value != "1" for value in environment.values()):
        raise ValueError("native thread environment must be explicitly one before setup")

    output.mkdir(parents=True)
    process, original, primary = psutil.Process(), None, None
    blocks, cleanup_errors, stage = [], [], "setup"
    try:
        bundles, metadata = {}, {}
        for name in sorted(paths):
            bundles[name], metadata[name] = _load_case(paths[name], predictors.get(name, "xgboost"))
        first = sorted(bundles)[0]
        shared = _SHARED_FILES if parent_path is None else ("encoder.json", "linear.npz")
        common = {name: metadata[first]["files"][name] for name in shared}
        if any(
            any(item["files"][f] != digest for f, digest in common.items())
            for item in metadata.values()
        ):
            raise ValueError(
                "cases require shared encoder, native-tree and LR coefficient bytes"
                if parent_path is None
                else "prefix cases require shared encoder and selected LR coefficient bytes"
            )
        parent = _prefix_contract(parent_path, paths, metadata) if parent_path is not None else None
        lineage_mode = (
            "identical_native_weights" if parent is None else "verified_frozen_parent_prefixes"
        )
        matrix = bundles[first].encoder.transform(rows)
        inputs = {size: matrix[:size] for size in batch_sizes}
        encoded_seals = {str(size): _encoded_sha256(value) for size, value in inputs.items()}
        source = _source_snapshot()
        original = process.cpu_affinity()
        if cpu_id not in original:
            raise ValueError("requested component CPU is outside inherited allowance")
        schedule = [
            {**entry, "batch_size": size}
            for size in batch_sizes
            for entry in build_schedule(sorted(bundles), repeats=repeats, seed=seed + size)
        ]
        plan = {
            "format_version": 1,
            "scope": _SCOPE,
            "pid": os.getpid(),
            "config": {
                "seed": seed,
                "repeats": repeats,
                "calls_per_case": calls_per_case,
                "warmup_calls": warmup_calls,
                "batch_sizes": list(batch_sizes),
                "cpu_id": cpu_id,
            },
            "rows_sha256": hashlib.sha256(canonical_json(rows)).hexdigest(),
            "encoded_sha256": encoded_seals,
            "provided_row_count": len(rows),
            "cases": metadata,
            "lineage_mode": lineage_mode,
            "prefix_parent": parent,
            "schedule": schedule,
            "source_tree": source,
            "runtime": _runtime(),
            "native_thread_environment": environment,
            "original_affinity": original,
            "clocks": {
                name: vars(time.get_clock_info(name)) for name in ("perf_counter", "process_time")
            },
            "clock_caveat": "advertised clock resolution is not effective process-CPU accounting granularity; do not interpret zero call CPU as zero work",
        }
        plan_seal = hashlib.sha256(canonical_json(plan) + b"\n").hexdigest()
        write_json(output / "plan.json", plan)
        _verify_plan(output, plan_seal)
        process.cpu_affinity([cpu_id])
        _placement(process, [cpu_id])
        for entry in schedule:
            name, size = entry["case_id"], entry["batch_size"]
            stage = f"case {name}, batch {size}, block {entry['repeat']}"
            _placement(process, [cpu_id])
            bundle, predictor = bundles[name], metadata[name]["predictor"]
            for _ in range(warmup_calls):
                bundle.predict_encoded(inputs[size], predictor=predictor)
            _placement(process, [cpu_id])
            rss_before = process.memory_info().rss
            observed = _measure(bundle, inputs[size], predictor, calls_per_case)
            relative = f"blocks/batch-{size:03d}/repeat-{entry['repeat']:02d}/{name}.json"
            record = {
                **entry,
                **observed,
                "predictor": predictor,
                "rss_before_bytes": rss_before,
                "rss_after_bytes": process.memory_info().rss,
            }
            intended = canonical_json(record) + b"\n"
            descriptor = MappingProxyType(
                {
                    "case_id": name,
                    "batch_size": size,
                    "repeat": entry["repeat"],
                    "file": relative,
                    "calls": calls_per_case,
                    "block_process_cpu_ns": observed["block_process_cpu_ns"],
                    "bytes": len(intended),
                    "sha256": hashlib.sha256(intended).hexdigest(),
                }
            )
            write_json(output / relative, record)
            blocks.append(descriptor)
            _placement(process, [cpu_id])
        _verify_plan(output, plan_seal)
        if _source_snapshot() != source:
            raise RuntimeError("component source changed during timing")
        for name, item in metadata.items():
            if any(file_sha256(paths[name] / f) != h for f, h in item["files"].items()):
                raise RuntimeError("component bundle changed during timing")
        if parent is not None and any(
            file_sha256(parent_path / f) != h for f, h in parent["files"].items()
        ):
            raise RuntimeError("component prefix parent changed during timing")
        if any(
            _encoded_sha256(value) != encoded_seals[str(size)] for size, value in inputs.items()
        ):
            raise RuntimeError("shared encoded component input changed")
        _placement(process, [cpu_id])
    except BaseException as error:
        primary = error
    finally:
        if original is not None:
            try:
                process.cpu_affinity(original)
                if process.cpu_affinity() != original:
                    raise RuntimeError("original component affinity did not restore")
            except BaseException as error:
                cleanup_errors.append(f"affinity restoration: {type(error).__name__}")
                if primary is None:
                    primary = error
                else:
                    primary.add_note("component affinity restoration also failed")
    if primary is not None:
        _record_failure(output, primary, stage, blocks, cleanup_errors)
        raise primary
    try:
        _verify_plan(output, plan_seal)
        report = _summarize(
            output, metadata, blocks, schedule, batch_sizes, calls_per_case, plan_seal
        )
        report["lineage_mode"] = lineage_mode
        report["prefix_parent"] = parent
        _verify_plan(output, plan_seal)
        pending = output / "report.pending.json"
        write_json(pending, report)
        _verify_plan(output, plan_seal)
        pending.rename(output / "report.json")
    except BaseException as error:
        _record_failure(output, error, "summary publication", blocks, cleanup_errors)
        raise
    return report


def _read_observation(output, descriptor, predictor):
    with (output / descriptor["file"]).open("rb") as stream:
        raw = stream.read(descriptor["bytes"] + 1)
    if len(raw) != descriptor["bytes"] or hashlib.sha256(raw).hexdigest() != descriptor["sha256"]:
        raise RuntimeError("component observation block seal mismatch")
    record = json.loads(raw)
    if (
        not isinstance(record, dict)
        or record.get("case_id") != descriptor["case_id"]
        or record.get("predictor") != predictor
    ):
        raise RuntimeError("component observation block identity mismatch")
    for field in ("batch_size", "repeat"):
        if type(record.get(field)) is not int or record[field] != descriptor[field]:
            raise RuntimeError("component observation block identity mismatch")
    for field in ("wall_ns", "process_cpu_ns"):
        values = record.get(field)
        if (
            not isinstance(values, list)
            or len(values) != descriptor["calls"]
            or any(type(value) is not int or value < 0 for value in values)
        ):
            raise RuntimeError("component observation block has invalid call arrays")
    for field in ("block_wall_ns", "block_process_cpu_ns", "rss_before_bytes", "rss_after_bytes"):
        if type(record.get(field)) is not int or record[field] < 0:
            raise RuntimeError("component observation block has invalid counters")
    if record["block_process_cpu_ns"] != descriptor["block_process_cpu_ns"]:
        raise RuntimeError("component observation block CPU counter mismatch")
    return record


def _summarize(output, metadata, blocks, schedule, batch_sizes, calls_per_case, plan_seal):
    costs = {}
    for name in sorted(metadata):
        costs[name] = {}
        for size in batch_sizes:
            selected = [b for b in blocks if b["case_id"] == name and b["batch_size"] == size]
            calls = [_read_observation(output, b, metadata[name]["predictor"]) for b in selected]
            wall = [v for b in calls for v in b["wall_ns"]]
            costs[name][str(size)] = {
                "encoded_api_wall_ns": _quantiles(wall),
                "amortized_wall_ns_per_row": _quantiles([v / size for v in wall]),
                "whole_block_cpu_ns_per_row": [
                    b["block_process_cpu_ns"] / (size * calls_per_case) for b in calls
                ],
                "sampled_whole_process_rss_bytes": [b["rss_after_bytes"] for b in calls],
            }
    return {
        "format_version": 1,
        "status": "completed",
        "scope": _SCOPE,
        "plan_sha256": plan_seal,
        "schedule": schedule,
        "blocks": [dict(block) for block in blocks],
        "cases": metadata,
        "costs": costs,
        "source_unchanged": True,
        "bundles_unchanged": True,
        "encoded_inputs_unchanged": True,
        "affinity_restored": True,
        "cleanup_errors": [],
        "measured_calls": len(schedule) * calls_per_case,
        "measured_encoded_rows": sum(item["batch_size"] * calls_per_case for item in schedule),
        "inference_note": "Call quantiles are descriptive; blocks, not repeated calls, are replication units. RSS includes all loaded candidates and is not per-model memory.",
    }
