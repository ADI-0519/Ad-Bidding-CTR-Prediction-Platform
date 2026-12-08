"""Complete-study run-level statistics and optional standard research figures."""

import json
import math
from pathlib import Path
from statistics import mean, median, stdev

from scipy.stats import t

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.benchmark import (
    validate_limits,
    validate_source_encoding_mode,
    validate_source_poll_tail_ns,
)
from ctr_platform.resource_observer import validate_resource_monitor_mode
from ctr_platform.study_design import resolve_contrasts


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def _statistics(values: list[float]) -> dict:
    average = mean(values) if values else None
    interval = None
    if len(values) >= 2:
        radius = float(t.ppf(0.975, len(values) - 1)) * stdev(values) / math.sqrt(len(values))
        interval = [average - radius, average + radius]
    return {
        "count": len(values),
        "mean": average,
        "median": median(values) if values else None,
        "min": min(values) if values else None,
        "max": max(values) if values else None,
        "ci95": interval,
    }


def _lag_statistics(times: list[float], values: list[float]) -> dict:
    slope = None
    if len(times) >= 2:
        center = mean(times)
        denominator = math.fsum((value - center) ** 2 for value in times)
        if denominator:
            value_center = mean(values)
            slope = (
                math.fsum(
                    (x - center) * (y - value_center) for x, y in zip(times, values, strict=True)
                )
                / denominator
            )
    return {
        "start": values[0] if values else None,
        "end": values[-1] if values else None,
        "max": max(values) if values else None,
        "slope_per_second": slope,
    }


def _cpu_cost(samples: list[dict], expected_pids: set[int] | None, errors: list[str]) -> dict:
    """One interval/counter calculation for workers and optional client roles."""
    result = {
        "eligible": False,
        "average_cores": None,
        "interval": None,
        "sample_count": sum(row["cpu_by_pid"] is not None for row in samples),
        "errors": list(errors),
    }
    if expected_pids is None and not result["errors"]:
        result["errors"].append("verified process identity is unavailable")
    for row in samples:
        counters = row["cpu_by_pid"]
        if counters is None:
            if not result["errors"]:
                result["errors"].append("CPU sample is missing or invalid")
        elif expected_pids is not None and set(counters) != expected_pids:
            result["errors"].append(
                f"PID set differs from verified identities at {row['monotonic_ns']}"
            )
    if len(samples) < 2 or samples[-1]["monotonic_ns"] <= samples[0]["monotonic_ns"]:
        result["errors"].append(
            "CPU requires at least two distinct sample timestamps and positive elapsed time"
        )
    elif not result["errors"]:
        for left, right in zip(samples[:-1], samples[1:], strict=True):
            if any(right["cpu_by_pid"][pid] < left["cpu_by_pid"][pid] for pid in expected_pids):
                result["errors"].append("a verified process cumulative CPU counter reset")
                break
        if not result["errors"]:
            elapsed = (samples[-1]["monotonic_ns"] - samples[0]["monotonic_ns"]) / 1e9
            try:
                delta = math.fsum(
                    samples[-1]["cpu_by_pid"][pid] - samples[0]["cpu_by_pid"][pid]
                    for pid in expected_pids
                )
                cores = _finite(delta / elapsed)
            except OverflowError:
                cores = None
            if cores is None or cores < 0:
                result["errors"].append("CPU delta is nonfinite or negative")
            else:
                result.update(
                    eligible=True,
                    average_cores=cores,
                    interval={
                        "start_monotonic_ns": samples[0]["monotonic_ns"],
                        "end_monotonic_ns": samples[-1]["monotonic_ns"],
                        "elapsed_seconds": elapsed,
                        "cpu_core_seconds": delta,
                        "verified_pids": sorted(expected_pids),
                    },
                )
    return result


def _process_record(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    pid = value.get("pid")
    cpu, rss = _finite(value.get("cpu_seconds")), _finite(value.get("rss_bytes"))
    return {
        "pid": pid if type(pid) is int and pid > 0 else None,
        "cpu_seconds": cpu if cpu is not None and cpu >= 0 else None,
        "rss_bytes": rss if rss is not None and rss >= 0 else None,
    }


def _optional_process_cost(samples: list[dict], role: str, pid: int | None) -> dict:
    rows, rss, errors = [], [], []
    if pid is None:
        errors.append(f"verified {role} identity is unavailable; row PIDs are not inferred")
    for row in samples:
        record = row["process_records"][role]
        known = pid is not None and record is not None and record["pid"] == pid
        counters = (
            {pid: record["cpu_seconds"]} if known and record["cpu_seconds"] is not None else None
        )
        rows.append({"monotonic_ns": row["monotonic_ns"], "cpu_by_pid": counters})
        rss.append(record["rss_bytes"] if known else None)
    cpu = _cpu_cost(rows, {pid} if pid is not None else None, errors)
    rss_known = bool(rss) and all(value is not None for value in rss)
    return {
        "pid": pid,
        "identity_verified": pid is not None,
        "included_in_source": False,
        "cpu_eligible": cpu["eligible"],
        "average_cores": cpu["average_cores"],
        "cpu_observation_interval": cpu["interval"],
        "cpu_sample_count": cpu["sample_count"],
        "cpu_errors": cpu["errors"],
        "rss_bytes": {"start": rss[0], "end": rss[-1], "peak": max(rss)}
        if rss_known
        else {"start": None, "end": None, "peak": None},
        "rss_scope": "same bound process in complete in-window rows; RSS can double-count shared pages",
    }


def _process_costs(samples: list[dict], summary: dict) -> dict:
    metadata = summary.get("experiment", {})
    metadata = metadata if isinstance(metadata, dict) else {}
    monitor = metadata.get("resource_monitor")
    monitor = monitor if isinstance(monitor, dict) else {}
    requested = metadata.get("requested", {})
    requested = requested if isinstance(requested, dict) else {}
    mode = monitor.get("mode", requested.get("resource_monitor_mode"))

    def pid(value):
        return value if type(value) is int and value > 0 else None

    source_pid = observer_pid = None
    if mode == "process":
        identity = monitor.get("source_identity")
        source_pid = pid(identity.get("pid")) if isinstance(identity, dict) else None
        candidate = pid(monitor.get("pid"))
        if (
            candidate is not None
            and pid(monitor.get("owned_spawn_pid")) == candidate
            and candidate != source_pid
        ):
            observer_pid = candidate
    elif mode == "thread":
        source_pid = pid(monitor.get("pid"))
    source = _optional_process_cost(samples, "source", source_pid)
    observer = _optional_process_cost(samples, "observer", observer_pid)
    if mode == "thread":
        observer.update(
            pid=source_pid,
            identity_verified=source_pid is not None,
            included_in_source=True,
            cpu_errors=[],
            reason="observer shares source process; use source cost once, not an extra zero process",
        )
    combined = {
        "average_cores": None,
        "cpu_observation_interval": None,
        "scope": "source plus distinct process observer only when both eligible intervals match; excludes workers/broker; RSS not summed",
    }
    if source["cpu_eligible"] and observer["cpu_eligible"]:
        a, b = source["cpu_observation_interval"], observer["cpu_observation_interval"]
        if (a["start_monotonic_ns"], a["end_monotonic_ns"]) == (
            b["start_monotonic_ns"],
            b["end_monotonic_ns"],
        ):
            delta = a["cpu_core_seconds"] + b["cpu_core_seconds"]
            cores = _finite(delta / a["elapsed_seconds"])
            if cores is not None:
                combined.update(
                    average_cores=cores,
                    cpu_observation_interval={
                        "start_monotonic_ns": a["start_monotonic_ns"],
                        "end_monotonic_ns": a["end_monotonic_ns"],
                        "elapsed_seconds": a["elapsed_seconds"],
                        "cpu_core_seconds": delta,
                    },
                )
    return {"source": source, "observer": observer, "combined_client": combined}


def _resources(path: Path, summary: dict) -> dict:
    result = {
        "available": path.is_file(),
        "complete_sample_count": 0,
        "errors": [],
        "cpu_errors": [],
        "cpu_eligible": False,
        "cpu_sample_count": 0,
        "cpu_observation_interval": None,
        "timeline": [],
        "worker_rss_sum_bytes": {"start": None, "end": None, "peak": None},
        "worker_cpu_core_seconds_per_elapsed_second": None,
        "cpu_population": "sum of worker process user+system CPU deltas / elapsed sample seconds; average cores, not percent",
        "rss_population": "sum of worker RSS; shared pages may be counted more than once",
        "process_costs": _process_costs([], summary),
    }
    if not path.is_file():
        result["errors"].append("resource trace missing")
        result["total_lag"] = _lag_statistics([], [])
        result["partitions"] = {}
        return result
    result["sha256"] = file_sha256(path)
    clock = summary.get("measurement_clock", {})
    clock = clock if isinstance(clock, dict) else {}
    start, end = clock.get("measure_start_monotonic_ns"), clock.get("measure_end_monotonic_ns")
    if type(start) is not int or type(end) is not int or end <= start:
        result["errors"].append("missing or invalid measurement window")
        result["total_lag"] = _lag_statistics([], [])
        result["partitions"] = {}
        return result
    expected_partitions = summary.get("experiment", {}).get("partitions")
    metadata = summary.get("experiment", {})
    verified = metadata.get("workers")
    requested = metadata.get("requested", {})
    requested_workers = requested.get("workers") if isinstance(requested, dict) else None
    expected_pids = None
    if (
        not isinstance(verified, list)
        or not verified
        or type(requested_workers) is not int
        or requested_workers < 1
        or len(verified) != requested_workers
        or any(
            not isinstance(item, dict) or type(item.get("pid")) is not int or item["pid"] <= 0
            for item in verified
        )
    ):
        result["cpu_errors"].append(
            "complete verified worker identities/count are missing or invalid"
        )
    else:
        ids = [item["pid"] for item in verified]
        if len(set(ids)) != len(ids):
            result["cpu_errors"].append("verified worker PID set contains duplicates")
        else:
            expected_pids = set(ids)
    selected = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
                stamp = row.get("monotonic_ns")
                if type(stamp) is not int:
                    raise ValueError("missing monotonic timestamp")
                if not start <= stamp < end:
                    continue
                if row.get("error") or row.get("lag_sample_complete") is not True:
                    continue
                partitions = row.get("partitions", [])
                if not partitions or (
                    expected_partitions is not None and len(partitions) != expected_partitions
                ):
                    raise ValueError("incomplete partition coverage")
                ids = [item["partition"] for item in partitions]
                if len(set(ids)) != len(ids):
                    raise ValueError("duplicate partition IDs")
                lags = {str(item["partition"]): _finite(item.get("lag")) for item in partitions}
                if any(value is None or value < 0 for value in lags.values()):
                    raise ValueError("invalid lag")
                workers = row.get("workers", [])
                if not workers:
                    raise ValueError("worker resource samples missing")
                rss = [_finite(item.get("rss_bytes")) for item in workers]
                if any(value is None or value < 0 for value in rss):
                    raise ValueError("invalid worker resource value")
                rss_total = _finite(sum(rss))
                if rss_total is None:
                    raise ValueError("invalid summed worker RSS")
                pids = [item.get("pid") for item in workers]
                cpu = [_finite(item.get("cpu_seconds")) for item in workers]
                row_cpu = None
                if any(type(pid) is not int or pid <= 0 for pid in pids) or len(set(pids)) != len(
                    pids
                ):
                    result["cpu_errors"].append(
                        f"resource line {line_number}: worker PIDs are missing, invalid or repeated"
                    )
                elif any(value is None or value < 0 for value in cpu):
                    result["cpu_errors"].append(
                        f"resource line {line_number}: worker CPU counter is missing or invalid"
                    )
                else:
                    row_cpu = dict(zip(pids, cpu, strict=True))
                selected.append(
                    {
                        "seconds": (stamp - start) / 1e9,
                        "total_lag": sum(lags.values()),
                        "partitions": lags,
                        "worker_rss_sum_bytes": rss_total,
                        "worker_cpu_seconds": _finite(sum(row_cpu.values()))
                        if row_cpu is not None
                        else None,
                        "worker_cpu_by_pid": row_cpu,
                        "worker_pids": sorted(row_cpu) if row_cpu is not None else None,
                        "monotonic_ns": stamp,
                        "process_records": {
                            role: _process_record(row.get(role)) for role in ("source", "observer")
                        },
                    }
                )
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                result["errors"].append(f"resource line {line_number}: {error}")
    selected.sort(key=lambda row: row["seconds"])
    result["timeline"] = selected
    result["complete_sample_count"] = len(selected)
    times = [row["seconds"] for row in selected]
    result["total_lag"] = _lag_statistics(times, [row["total_lag"] for row in selected])
    partition_ids = sorted({name for row in selected for name in row["partitions"]})
    result["partitions"] = {
        name: _lag_statistics(
            [row["seconds"] for row in selected if name in row["partitions"]],
            [row["partitions"][name] for row in selected if name in row["partitions"]],
        )
        for name in partition_ids
    }
    if selected:
        result["worker_rss_sum_bytes"] = {
            "start": selected[0]["worker_rss_sum_bytes"],
            "end": selected[-1]["worker_rss_sum_bytes"],
            "peak": max(row["worker_rss_sum_bytes"] for row in selected),
        }
    cpu = _cpu_cost(
        [
            {"monotonic_ns": row["monotonic_ns"], "cpu_by_pid": row["worker_cpu_by_pid"]}
            for row in selected
        ],
        expected_pids,
        result["cpu_errors"],
    )
    result["cpu_errors"], result["cpu_sample_count"], result["cpu_eligible"] = (
        cpu["errors"],
        cpu["sample_count"],
        cpu["eligible"],
    )
    result["worker_cpu_core_seconds_per_elapsed_second"] = cpu["average_cores"]
    if cpu["interval"] is not None:
        result["cpu_observation_interval"] = {
            **cpu["interval"],
            "worker_cpu_core_seconds": cpu["interval"]["cpu_core_seconds"],
            "verified_worker_pids": cpu["interval"]["verified_pids"],
        }
    result["process_costs"] = _process_costs(selected, summary)
    return result


_IDENTITY_FIELDS = ("bundle_id", "source_sha256", "source_tree_sha256")
_RUNTIME_FIELDS = ("python", "platform", "packages", "librdkafka")
_CONTROL_FIELDS = (*_IDENTITY_FIELDS, "runtime", "partitions", "broker_environment_sha256")
_COMMON_FIELDS = ("warmup_seconds", "measure_seconds", "drain_seconds", "ttl_ms", "max_records")
_ALLOCATION_FIELDS = ("source_cpu_ids", "worker_cpu_ids", "bootstrap_servers")
_CASE_DEFAULTS = {
    "batch_wait_ms": 5,
    "scoring_mode": "vectorized",
    "source_encoding_mode": "per_record",
    "resource_monitor_mode": "thread",
    "source_poll_tail_ns": 0,
    "audit_writer_mode": "shared",
    "audit_buffer_bytes": 8192,
}


def _present_control(name: str, value: object) -> bool:
    if name in _IDENTITY_FIELDS:
        return isinstance(value, str) and bool(value.strip())
    return value is not None


def _controls_known(run: dict) -> bool:
    return run.get("comparison_controls_valid") is True and all(
        _present_control(name, run.get(name)) for name in _CONTROL_FIELDS
    )


def _control_inventory(runs: list[dict]) -> tuple[dict, bool, bool]:
    controls = {}
    for name in _CONTROL_FIELDS:
        # Canonical keys allow recorded runtime dictionaries to be deduplicated
        # without treating package insertion order as a different environment.
        values = {
            json.dumps(row[name], sort_keys=True): row[name]
            for row in runs
            if _present_control(name, row.get(name))
        }
        controls[name] = [values[key] for key in sorted(values)]
    unknown = not runs or any(not _controls_known(row) for row in runs)
    consistent = not unknown and all(len(values) == 1 for values in controls.values())
    return controls, unknown, consistent


def _comparison_errors(left: dict, right: dict) -> list[str]:
    errors = [
        f"{role} comparison controls are incomplete or do not match the plan"
        for role, run in (("baseline", left), ("treatment", right))
        if run.get("comparison_controls_valid") is not True
    ]
    for name in _CONTROL_FIELDS:
        if not _present_control(name, left.get(name)) or not _present_control(
            name, right.get(name)
        ):
            errors.append(f"{name} is missing or invalid in one or both paired runs")
        elif name == "runtime":
            for field in _RUNTIME_FIELDS:
                if left[name][field] != right[name][field]:
                    errors.append(f"runtime.{field} differs between paired runs")
        elif left[name] != right[name]:
            errors.append(f"{name} differs between paired runs")
    return errors


def _normalized_sha256(value: object) -> str | None:
    if (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdefABCDEF" for character in value)
    ):
        return value.lower()
    return None


def _environment_controls(metadata: dict, errors: list[str]) -> dict:
    result = {"runtime": None, "partitions": None, "broker_environment_sha256": None}
    runtime = metadata.get("runtime")
    normalized = {}
    for field in _RUNTIME_FIELDS:
        value = runtime.get(field) if isinstance(runtime, dict) else None
        if field == "packages":
            valid = (
                isinstance(value, dict)
                and bool(value)
                and all(
                    isinstance(name, str)
                    and bool(name.strip())
                    and isinstance(version, str)
                    and bool(version.strip())
                    for name, version in value.items()
                )
            )
        else:
            valid = isinstance(value, str) and bool(value.strip())
        if valid:
            normalized[field] = value
        else:
            errors.append(f"runtime.{field} is missing or invalid")
    if len(normalized) == len(_RUNTIME_FIELDS):
        result["runtime"] = normalized
    partitions = metadata.get("partitions")
    if type(partitions) is int and partitions > 0:
        result["partitions"] = partitions
    else:
        errors.append("partitions is missing or invalid")
    fingerprint = _normalized_sha256(metadata.get("broker_environment_sha256"))
    if fingerprint is not None:
        result["broker_environment_sha256"] = fingerprint
    else:
        errors.append("broker_environment_sha256 is missing or invalid")
    return result


def _matches_planned(name: str, actual: object, expected: object) -> bool:
    if name == "source_poll_tail_ns":
        try:
            return validate_source_poll_tail_ns(actual) == validate_source_poll_tail_ns(expected)
        except (ValueError, TypeError):
            return False
    if name in ("source_encoding_mode", "resource_monitor_mode"):
        validator = (
            validate_source_encoding_mode
            if name == "source_encoding_mode"
            else validate_resource_monitor_mode
        )
        try:
            return validator(actual) == validator(expected)
        except (ValueError, TypeError):
            return False
    if name == "bootstrap_servers":
        return (
            isinstance(actual, str)
            and bool(actual.strip())
            and isinstance(expected, str)
            and bool(expected.strip())
            and actual == expected
        )
    if name in ("source_cpu_ids", "worker_cpu_ids"):

        def mask(value):
            if value is None:
                return None
            if (
                not isinstance(value, list)
                or not value
                or any(type(cpu) is not int or cpu < 0 for cpu in value)
                or len(set(value)) != len(value)
            ):
                raise ValueError("invalid CPU mask")
            return sorted(value)

        try:
            return mask(actual) == mask(expected)
        except ValueError:
            return False
    # Python's True == 1 must not turn corrupted timing metadata into a match.
    if isinstance(actual, bool) or isinstance(expected, bool):
        return False
    return actual == expected


def _artifact_seal(root: Path, path: Path) -> dict:
    if not path.resolve().is_relative_to(root):
        raise ValueError("artifact must remain inside its evidence root")
    return {
        "relative_path": path.relative_to(root).as_posix(),
        "byte_length": path.stat().st_size,
        "sha256": file_sha256(path),
    }


def _artifact_object(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("artifact must be an object")
    return value


def _recorded_conflicts(left: dict, right: dict, prefix: str) -> list[str]:
    """Compare only independently recorded fields; never backfill missing fields."""
    errors = []
    for name in sorted(left.keys() & right.keys()):
        a, b = left[name], right[name]
        field = f"{prefix}.{name}"
        if isinstance(a, dict) and isinstance(b, dict):
            errors.extend(_recorded_conflicts(a, b, field))
        elif isinstance(a, bool) != isinstance(b, bool) or a != b:
            errors.append(f"conflicting recorded {field}")
    return errors


def _controller_artifacts(root: Path) -> list[dict]:
    artifacts = []
    for path in [*sorted(root.glob("progress-*.json")), root / "study_status.json"]:
        if not path.is_file():
            continue
        artifact = {"relative_path": path.name, "seal": None, "value": None, "errors": []}
        try:
            artifact["seal"] = _artifact_seal(root, path)
            artifact["value"] = _artifact_object(path)
            canonical_json(artifact["value"])
            if path.name == "study_status.json":
                records = artifact["value"].get("runs", [])
                if not isinstance(records, list) or any(
                    not isinstance(row, dict) for row in records
                ):
                    raise ValueError("controller runs must be a list of objects")
        except (ValueError, TypeError, OSError) as error:
            artifact["errors"].append(f"{path.name} invalid: {str(error)[:512]}")
        artifacts.append(artifact)
    return artifacts


def _run_controller_evidence(entry: dict, artifacts: list[dict], result: dict) -> None:
    keys = ("case_id", "repeat", "relative_output")
    previous = None
    for artifact in artifacts:
        value = artifact["value"]
        if not isinstance(value, dict):
            continue
        records = (
            value.get("runs", []) if artifact["relative_path"] == "study_status.json" else [value]
        )
        if not isinstance(records, list):
            continue
        for record in records:
            # A bad sibling/root field prevents controller completeness, but
            # cannot erase an independently parseable matching failure record.
            if not isinstance(record, dict):
                continue
            matching = all(
                key in record
                and type(record[key]) is type(entry[key])
                and record[key] == entry[key]
                for key in keys
            )
            related = record.get("relative_output") == entry["relative_output"] or (
                record.get("case_id") == entry["case_id"]
                and type(record.get("repeat")) is int
                and record["repeat"] == entry["repeat"]
            )
            if not matching:
                if related:
                    result["errors"].append(
                        f"conflicting controller run identity in {artifact['relative_path']}"
                    )
                    if artifact["seal"] not in result["artifact_seals"]["controller"]:
                        result["artifact_seals"]["controller"].append(artifact["seal"])
                continue
            if artifact["seal"] not in result["artifact_seals"]["controller"]:
                result["artifact_seals"]["controller"].append(artifact["seal"])
            recorded = {name: record[name] for name in ("status", "claim_valid") if name in record}
            if previous is not None:
                result["errors"].extend(
                    f"conflicting controller records: {error}"
                    for error in _recorded_conflicts(previous, recorded, "controller")
                )
            previous = recorded
            if record.get("status") == "failed":
                result["controller_failed"] = True
                if artifact["relative_path"] not in result["controller_failure_origin"]:
                    result["controller_failure_origin"].append(artifact["relative_path"])
                reason = record.get("error")
                result["failure_reasons"].append(
                    reason[:1024]
                    if isinstance(reason, str)
                    else "controller record reports failure"
                )
            elif record.get("status") != "completed" or record.get("claim_valid") is not True:
                result["errors"].append(
                    f"controller completion/audit flag is invalid in {artifact['relative_path']}"
                )


def _select_run_artifacts(root: Path, directory: Path, result: dict) -> dict | None:
    """Select real inputs for one shared extractor; never persist an experiment substitute."""
    failure_path = directory / "failure.json"
    failure = None
    if failure_path.is_file():
        result["controller_failed"] = True
        result["controller_failure_origin"].append("failure.json")
        try:
            seal = result["artifact_seals"]["failure"] = _artifact_seal(root, failure_path)
            result["failure_sha256"] = seal["sha256"]
            failure = _artifact_object(failure_path)
            if isinstance(failure.get("experiment"), dict):
                result["metadata_origin"] = "failure.experiment"
            reason = failure.get("error")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("failure error is missing or invalid")
            result["failure_reasons"].append(reason[:1024])
        except (ValueError, TypeError, OSError) as error:
            message = f"failure artifact invalid: {str(error)[:512]}"
            result["errors"].append(message)
            result["failure_reasons"].append(message)
    path = directory / "experiment.json"
    normal = path.is_file()
    if not normal:
        result["errors"].append("experiment summary missing")
        path = directory / "measurement/summary.json"
        if not failure_path.is_file() or not path.is_file():
            return None
        # Missing normal output is expected for this fallback, not a missing metric.
        result["errors"].remove("experiment summary missing")
    result["measurement_origin"] = "experiment_summary" if normal else "failed_measurement_summary"
    result["audit_valid_origin"] = f"{result['measurement_origin']}.claim_valid"
    result["metadata_origin"] = "experiment_summary.experiment" if normal else None
    try:
        seal = result["artifact_seals"]["measurement"] = _artifact_seal(root, path)
        if normal:
            result["experiment_sha256"] = seal["sha256"]
        summary = _artifact_object(path)
    except (ValueError, TypeError, OSError) as error:
        result["errors"].append(
            f"{result['measurement_origin']} summary invalid: {str(error)[:512]}"
        )
        result["status"] = "invalid_artifact"
        return None
    failure_metadata = failure.get("experiment") if isinstance(failure, dict) else None
    if failure_path.is_file() and not isinstance(failure_metadata, dict):
        result["errors"].append("failure experiment metadata is missing or invalid")
    if normal:
        metadata = summary.get("experiment")
        if isinstance(metadata, dict) and isinstance(failure_metadata, dict):
            result["errors"].extend(_recorded_conflicts(metadata, failure_metadata, "experiment"))
    else:
        metadata = failure_metadata
        if isinstance(metadata, dict):
            result["metadata_origin"] = "failure.experiment"
            measured_metadata = summary.get("experiment")
            if isinstance(measured_metadata, dict):
                result["errors"].extend(
                    _recorded_conflicts(metadata, measured_metadata, "experiment")
                )
        # This transient view contains only recorded fields and is never serialized.
        summary = {**summary, "experiment": metadata}
    if not isinstance(metadata, dict):
        result["errors"].append("experiment metadata must be an object")
        summary = {**summary, "experiment": {}}
    else:
        config, requested = summary.get("config"), metadata.get("requested")
        if isinstance(config, dict) and isinstance(requested, dict):
            result["errors"].extend(
                _recorded_conflicts(config, requested, "measurement config/requested")
            )
    return summary


def _read_run(root: Path, entry: dict, case: dict, study: dict, controller: list[dict]) -> dict:
    directory = (root / entry["relative_output"]).resolve()
    if (
        directory == root
        or not directory.is_relative_to(root)
        or Path(entry["relative_output"]).is_absolute()
    ):
        raise ValueError("run output must be a relative path inside the study root")
    result = {
        "repeat": entry["repeat"],
        "relative_output": entry["relative_output"],
        "status": "incomplete",
        "valid": False,
        "audit_valid": None,
        "comparison_controls_valid": False,
        "errors": [],
        "goodput": None,
        "p99_ms": None,
        "deadline_success": None,
        "resources": None,
        "score_support": None,
        "measurement_origin": None,
        "metadata_origin": None,
        "audit_valid_origin": None,
        "controller_failed": False,
        "controller_failure_origin": [],
        "failure_reasons": [],
        "artifact_seals": {"controller": []},
    }
    _run_controller_evidence(entry, controller, result)
    summary = _select_run_artifacts(root, directory, result)
    if summary is None:
        if result["controller_failed"]:
            result["status"] = "failed"
            result["errors"].extend(
                f"controller failure: {reason}" for reason in result["failure_reasons"]
            )
        return result
    try:
        rates = summary.get("rates_per_second")
        latencies = summary.get("latency_ms")
        result["goodput"] = (
            _finite(rates.get("deadline_valid_goodput")) if isinstance(rates, dict) else None
        )
        result["p99_ms"] = _finite(latencies.get("p99")) if isinstance(latencies, dict) else None
        result["deadline_success"] = _finite(summary.get("service_deadline_success"))
        counts = summary.get("counts", {})
        result["score_support"] = {
            name: counts.get(name)
            if isinstance(counts, dict) and type(counts.get(name)) is int and counts[name] >= 0
            else None
            for name in (
                "scheduled",
                "sent",
                "input_acknowledged",
                "completed",
                "expired",
                "timely",
                "invalid",
                "unsent",
            )
        }
        support = result["score_support"]
        scored, timely = support["completed"], support["timely"]
        support["late_scored"] = (
            scored - timely
            if scored is not None and timely is not None and timely <= scored
            else None
        )
        for source_name, count_name in (
            ("missing_acknowledged_ids", "unresolved_acknowledged_count"),
            ("unknown_ack_ids", "unknown_ack_count"),
        ):
            values = summary.get(source_name)
            support[count_name] = (
                len(values)
                if (
                    isinstance(values, list)
                    and all(isinstance(value, str) and bool(value.strip()) for value in values)
                    and len(set(values)) == len(values)
                )
                else None
            )
        if result["goodput"] is None:
            result["errors"].append("required goodput is absent or nonfinite")
        if result["deadline_success"] is None or not 0 <= result["deadline_success"] <= 1:
            result["errors"].append("required deadline success is absent or invalid")
        result["audit_valid"] = summary.get("claim_valid") is True
        result["valid"] = result["audit_valid"]
        metadata = summary.get("experiment", {})
        if not isinstance(metadata, dict):
            raise ValueError("experiment metadata must be an object")
        requested = metadata.get("requested", {})
        if not isinstance(requested, dict):
            requested = {}
            result["errors"].append("requested controls are missing or invalid")
        # Invalid untrusted metadata must not poison the strict final report.
        # The raw summary remains hash-addressed; finite metrics above survive.
        canonical_json(requested)
        result["requested"] = requested
        for name in ("bundle_id", "source_sha256"):
            value = summary.get(name)
            result[name] = value if _present_control(name, value) else None
        source_tree = metadata.get("source_tree")
        code_identity = source_tree.get("sha256") if isinstance(source_tree, dict) else None
        result["source_tree_sha256"] = (
            code_identity if _present_control("source_tree_sha256", code_identity) else None
        )
        if any(not _present_control(name, result[name]) for name in _IDENTITY_FIELDS):
            result["errors"].append("model, source or code identity is missing or invalid")
        result.update(_environment_controls(metadata, result["errors"]))
        planned_broker = _normalized_sha256(study.get("broker_environment_sha256"))
        if planned_broker is None:
            result["errors"].append("planned broker_environment_sha256 is missing or invalid")
        elif result["broker_environment_sha256"] != planned_broker:
            result["errors"].append("broker_environment_sha256 differs from frozen study plan")
        common = study.get("common", {})
        for label, controls, rate in (
            ("planned shared", common, case.get("rate")),
            ("requested", requested, requested.get("rate")),
        ):
            values = controls if isinstance(controls, dict) else {}
            try:
                validate_limits(rate, **{name: values.get(name) for name in _COMMON_FIELDS})
            except (ValueError, TypeError, OverflowError) as error:
                result["errors"].append(f"{label} numeric controls invalid: {error}")
        for name in (*_COMMON_FIELDS, *_ALLOCATION_FIELDS):
            planned = common if name in _COMMON_FIELDS else study
            if not isinstance(planned, dict) or name not in planned:
                result["errors"].append(f"planned shared control {name} is missing")
            elif name not in requested or not _matches_planned(
                name, requested[name], planned[name]
            ):
                result["errors"].append(f"requested {name} is missing or differs from shared plan")
        for name in ("rate", "workers", "batch_size", *_CASE_DEFAULTS):
            expected = case.get(name, _CASE_DEFAULTS.get(name))
            if (
                name not in requested
                or expected is None
                or not _matches_planned(name, requested[name], expected)
            ):
                result["errors"].append(f"requested {name} differs from planned case")
        result["comparison_controls_valid"] = not result["errors"]
        result["valid"] = result["valid"] and result["comparison_controls_valid"]
        result["status"] = "valid" if result["valid"] else "invalid"
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        result["status"] = "invalid_artifact"
        result["errors"].append(f"experiment summary invalid: {str(error)[:512]}")
        result["valid"] = False
    try:
        resource_path = directory / "resources.jsonl"
        if resource_path.is_file() and not resource_path.resolve().is_relative_to(root):
            raise ValueError("resource artifact must remain inside the study root")
        result["resources"] = _resources(resource_path, summary)
        if result["resources"]["complete_sample_count"] < 1 or result["resources"]["errors"]:
            result["valid"] = False
            result["status"] = "invalid_resource_evidence"
            result["errors"].append("resource evidence is incomplete or incoherent")
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
        result["status"] = "invalid_resource_evidence"
        result["errors"].append(f"resource artifact invalid: {str(error)[:512]}")
        result["valid"] = False
    if result["controller_failed"]:
        result["status"] = "failed"
        result["valid"] = False
        result["errors"].extend(
            f"controller failure: {reason}" for reason in result["failure_reasons"]
        )
    return result


_CPU_METRIC = "worker_cpu_core_seconds_per_elapsed_second"
_METRIC_UNITS = {
    "goodput": "predictions/second",
    "p99_ms": "milliseconds",
    _CPU_METRIC: "average CPU cores",
}
_METRIC_POPULATIONS = {
    "goodput": "measurement-cohort timely scores observed inside the measurement window / declared measured seconds",
    "p99_ms": "per-run p99 of scored measured-cohort outcomes observed by bounded drain; not pooled quantiles; expired/missing outcomes excluded",
    _CPU_METRIC: "verified worker-only CPU delta / its actual in-window resource-sample elapsed interval; source and observer excluded; not CPU per prediction or pure model cost",
}


def _metric_value(run: dict | None, name: str) -> float | None:
    if run is None:
        return None
    value = (run.get("resources") or {}).get(name) if name == _CPU_METRIC else run.get(name)
    return _finite(value)


def _metric_errors(run: dict, name: str, value: float | None) -> list[str]:
    if value is None:
        if name == _CPU_METRIC:
            return list((run.get("resources") or {}).get("cpu_errors", [])) or [
                "worker CPU metric is unavailable"
            ]
        return [f"{name} is unavailable or nonfinite"]
    if value < 0:
        return [f"{name} must be nonnegative"]
    if name == _CPU_METRIC and (run.get("resources") or {}).get("cpu_eligible") is not True:
        return ["worker CPU metric eligibility is missing or invalid"]
    return []


def _pair_metrics(baseline: dict, treatment: dict, repeats: list[int]) -> dict:
    left_runs = {row["repeat"]: row for row in baseline["runs"]}
    right_runs = {row["repeat"]: row for row in treatment["runs"]}
    metrics = {
        name: {
            "planned_pair_count": len(repeats),
            "pairs": [],
            "missing_pair_repeats": [],
            "missing_pair_details": [],
            "unit": unit,
            "direction": f"treatment minus baseline {unit}",
            "population": _METRIC_POPULATIONS[name],
        }
        for name, unit in _METRIC_UNITS.items()
    }
    for repeat in repeats:
        left, right = left_runs.get(repeat), right_runs.get(repeat)
        comparison_errors = (
            _comparison_errors(left, right) if left is not None and right is not None else []
        )
        run_errors = [
            f"{role}: {error}"
            for role, run in (("baseline", left), ("treatment", right))
            if run is not None
            for error in run["errors"]
        ]
        for name, metric in metrics.items():
            a, b = _metric_value(left, name), _metric_value(right, name)
            if left is None or right is None or a is None or b is None:
                metric["missing_pair_repeats"].append(repeat)
                metric["missing_pair_details"].append(
                    {
                        "repeat": repeat,
                        "baseline_errors": ["run missing"]
                        if left is None
                        else _metric_errors(left, name, a),
                        "treatment_errors": ["run missing"]
                        if right is None
                        else _metric_errors(right, name, b),
                    }
                )
                continue
            difference = _finite(b - a)
            if difference is None:
                metric["missing_pair_repeats"].append(repeat)
                metric["missing_pair_details"].append(
                    {"repeat": repeat, "error": "paired delta is nonfinite"}
                )
                continue
            metric_errors = [
                f"{role}: {error}"
                for role, run, value in (("baseline", left, a), ("treatment", right, b))
                for error in _metric_errors(run, name, value)
            ]
            metric["pairs"].append(
                {
                    "repeat": repeat,
                    "baseline_value": a,
                    "treatment_value": b,
                    "difference": difference,
                    "valid": left["valid"]
                    and right["valid"]
                    and not comparison_errors
                    and not metric_errors,
                    "controls_match": not comparison_errors,
                    "comparison_errors": comparison_errors + run_errors,
                    "metric_errors": metric_errors,
                    "baseline_score_support": left["score_support"],
                    "treatment_score_support": right["score_support"],
                    **(
                        {
                            "baseline_cpu_observation_interval": left["resources"][
                                "cpu_observation_interval"
                            ],
                            "treatment_cpu_observation_interval": right["resources"][
                                "cpu_observation_interval"
                            ],
                        }
                        if name == _CPU_METRIC
                        else {}
                    ),
                }
            )
    for metric in metrics.values():
        metric["n"] = metric["available_pair_count"] = len(metric["pairs"])
        metric["valid_pair_count"] = sum(row["valid"] for row in metric["pairs"])
        metric["difference_statistics"] = _statistics(
            [row["difference"] for row in metric["pairs"]]
        )
        metric["evidence_complete"] = bool(repeats) and metric["valid_pair_count"] == len(repeats)
    return metrics


def analyze_study(root_dir: Path, output_dir: Path) -> dict:
    """Describe every scheduled run; incomplete/invalid cases cannot certify capacity."""
    root, output = Path(root_dir).resolve(), Path(output_dir)
    if output.exists():
        raise FileExistsError(f"analysis output exists: {output}")
    plan_path = root / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("format_version") != 1:
        raise ValueError("unsupported study plan version")
    definitions = plan["config"]["cases"]
    cases = {}
    for definition in definitions:
        name = definition["case_id"]
        if not isinstance(name, str) or not name.strip() or name in cases:
            raise ValueError("invalid or duplicate planned case ID")
        cases[name] = {"config": definition, "runs": []}
    contrast_definitions = resolve_contrasts(plan["config"], list(cases))
    declared_repeats = plan["config"].get("repeats")
    if "repeats" in plan["config"] and (
        type(declared_repeats) is not int or not 1 <= declared_repeats <= 20
    ):
        raise ValueError("repeats must be a builtin integer within [1,20]")
    expected_repeats = (
        range(declared_repeats) if type(declared_repeats) is int and declared_repeats > 0 else ()
    )
    controller_artifacts = _controller_artifacts(root)
    seen = set()
    for entry in plan["schedule"]:
        name, repeat = entry["case_id"], entry["repeat"]
        if name not in cases or type(repeat) is not int or repeat < 0:
            raise ValueError("schedule references an invalid case or repeat")
        if expected_repeats and repeat not in expected_repeats:
            raise ValueError("schedule repeat exceeds the declared repetition count")
        if (name, repeat) in seen:
            raise ValueError("duplicate case/repeat schedule entry")
        seen.add((name, repeat))
        cases[name]["runs"].append(
            _read_run(root, entry, cases[name]["config"], plan["config"], controller_artifacts)
        )
    for case in cases.values():
        runs = sorted(case["runs"], key=lambda row: row["repeat"])
        case["runs"] = runs
        values = [row["goodput"] for row in runs if row["goodput"] is not None]
        p99 = [row["p99_ms"] for row in runs if row["p99_ms"] is not None]
        success = [row["deadline_success"] for row in runs if row["deadline_success"] is not None]
        worker_cpu = [
            value for row in runs if (value := _metric_value(row, _CPU_METRIC)) is not None
        ]
        resource_complete = bool(runs) and all(
            row["resources"]
            and row["resources"]["complete_sample_count"] > 0
            and not row["resources"]["errors"]
            for row in runs
        )
        _, controls_unknown, controls_consistent = _control_inventory(runs)
        case.update(
            {
                "n": len(runs),
                "planned_count": len(expected_repeats) if expected_repeats else len(runs),
                "observed_count": len(values),
                "valid_count": sum(row["valid"] for row in runs),
                "invalid_count": sum(row["status"] not in ("valid", "incomplete") for row in runs),
                "incomplete_count": sum(row["status"] == "incomplete" for row in runs),
                "goodput": _statistics(values),
                "p99_ms_mean": mean(p99) if p99 else None,
                "p99_ms": _statistics(p99),
                "p99_run_count": len(p99),
                "deadline_success_mean": mean(success) if success else None,
                "deadline_success_run_count": len(success),
                "resource_evidence_complete": resource_complete,
                _CPU_METRIC: _statistics(worker_cpu),
                "worker_cpu_run_count": len(worker_cpu),
                "worker_cpu_valid_run_count": sum(
                    row["valid"]
                    and not _metric_errors(row, _CPU_METRIC, _metric_value(row, _CPU_METRIC))
                    for row in runs
                ),
                "controls_unknown": controls_unknown,
                "controls_consistent": controls_consistent,
                "evidence_complete": resource_complete
                and controls_consistent
                and (not expected_repeats or len(runs) == len(expected_repeats))
                and all(row["valid"] for row in runs),
            }
        )
    contrasts = {}
    for name, (baseline_name, treatment_name) in contrast_definitions.items():
        baseline, case = cases[baseline_name], cases[treatment_name]
        if case["config"].get("rate") != baseline["config"].get("rate"):
            contrasts[name] = {"status": "not_comparable", "reason": "offered rates differ", "n": 0}
            continue
        repeats = sorted(
            {row["repeat"] for row in baseline["runs"] + case["runs"]} | set(expected_repeats)
        )
        metrics = _pair_metrics(baseline, case, repeats)
        goodput = metrics["goodput"]
        contrasts[name] = {
            "status": "descriptive",
            "baseline_case": baseline_name,
            "treatment_case": treatment_name,
            "direction": "treatment minus baseline predictions/second",
            "planned_pair_count": len(repeats),
            "n": goodput["n"],
            "valid_pair_count": goodput["valid_pair_count"],
            "missing_pair_repeats": goodput["missing_pair_repeats"],
            "pairs": goodput["pairs"],
            "goodput_difference": goodput["difference_statistics"],
            "p99_ms_difference": metrics["p99_ms"]["difference_statistics"],
            f"{_CPU_METRIC}_difference": metrics[_CPU_METRIC]["difference_statistics"],
            "metrics": metrics,
        }
    all_runs = [row for case in cases.values() for row in case["runs"]]
    controls, controls_unknown, controls_consistent = _control_inventory(all_runs)
    controller_status = None
    controller_errors = [error for artifact in controller_artifacts for error in artifact["errors"]]
    controller_complete = not controller_errors and all(
        not row["controller_failed"]
        and row["measurement_origin"] is not None
        and not any("controller" in error for error in row["errors"])
        for row in all_runs
    )
    for artifact in controller_artifacts:
        if artifact["relative_path"] == "study_status.json":
            controller_status = artifact["value"]
            if artifact["errors"]:
                controller_status = {"error": "invalid controller status artifact"}
            controller_complete = controller_complete and (
                isinstance(controller_status, dict)
                and controller_status.get("all_evidence_valid") is True
                and type(controller_status.get("failed")) is int
                and controller_status["failed"] == 0
                and type(controller_status.get("incomplete")) is int
                and controller_status["incomplete"] == 0
                and type(controller_status.get("scheduled")) is int
                and controller_status["scheduled"] == len(plan["schedule"])
            )
    for contrast in contrasts.values():
        for metric in contrast.get("metrics", {}).values():
            metric["evidence_complete"] = (
                metric["evidence_complete"] and controls_consistent and controller_complete
            )
    report = {
        "format_version": 1,
        "study_root": str(root),
        "plan_sha256": file_sha256(plan_path),
        "study_config": plan["config"],
        "cases": cases,
        "contrasts": contrasts,
        "metric_evidence_complete": {
            name: bool(contrasts)
            and all(
                contrast.get("metrics", {}).get(name, {}).get("evidence_complete") is True
                for contrast in contrasts.values()
            )
            for name in _METRIC_UNITS
        },
        "controls": controls,
        "controls_consistent": controls_consistent,
        "controls_unknown": controls_unknown,
        "controller_status": controller_status,
        "controller_artifact_seals": [
            artifact["seal"] for artifact in controller_artifacts if artifact["seal"] is not None
        ],
        "controller_errors": controller_errors,
        "controller_evidence_complete": controller_complete
        if controller_artifacts or not controller_complete
        else None,
        "analyzer_provenance": {
            name: _artifact_seal(
                Path(__file__).resolve().parent.parent, Path(__file__).with_name(name)
            )
            for name in ("analysis.py", "study_design.py")
        },
        "evidence_complete": bool(cases)
        and controls_consistent
        and controller_complete
        and all(case["evidence_complete"] for case in cases.values()),
        "statistics_population": "all available finite run metrics, including audit-invalid runs; missing runs are not imputed",
        "ci_method": "two-sided Student-t 95% CI for the mean across independent runs; n<2 yields null",
        "ci_assumptions": "independent approximately normal run effects; intervals do not remove drift or systematic bias",
        "p99_population": "mean of per-run p99 values, not a pooled request p99; individual values remain visible",
        "resource_population": "error-free complete samples inside each half-open measurement window; slopes are descriptive",
        "replay_note": "fixed payload corpus and stable occurrence keys; repeated system runs are not independent new ML examples",
        "interpretation": "audit completeness is not SLO attainment or proof of sustained capacity; no required positive gain",
    }
    output.mkdir(parents=True)
    write_json(output / "analysis.json", report)
    return report


def render_study(report: dict, output_dir: Path) -> list[Path]:
    """Explicitly export standard SVG/PNG plots; requires the research extras."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    output = Path(output_dir)
    names = ("goodput", "latency", "lag")
    paths = [output / f"{name}.{extension}" for name in names for extension in ("svg", "png")]
    if any(path.exists() for path in paths):
        raise FileExistsError("research figure output already exists")
    output.mkdir(parents=True, exist_ok=True)
    labels = list(report["cases"])
    figures = {
        name: Figure(figsize=(max(7, len(labels) * 1.5), 4.8), constrained_layout=True)
        for name in names
    }
    axes = {name: figure.subplots() for name, figure in figures.items()}
    for index, name in enumerate(labels):
        case = report["cases"][name]
        stats = case["goodput"]
        if stats["mean"] is not None:
            bar = axes["goodput"].bar(index, stats["mean"], color="#4477AA")
            if not case["evidence_complete"]:
                bar[0].set_hatch("//")
            if stats["ci95"] is not None:
                axes["goodput"].errorbar(
                    index,
                    stats["mean"],
                    yerr=[[stats["mean"] - stats["ci95"][0]], [stats["ci95"][1] - stats["mean"]]],
                    color="black",
                    capsize=4,
                    fmt="none",
                )
        else:
            axes["goodput"].text(index, 0, "missing", ha="center", va="bottom")
        for run in case["runs"]:
            if run["goodput"] is not None:
                axes["goodput"].scatter(
                    index,
                    run["goodput"],
                    color="black" if run["valid"] else "#CC3311",
                    marker="o" if run["valid"] else "x",
                    s=20,
                    zorder=3,
                )
        if case["p99_ms_mean"] is not None:
            axes["latency"].bar(
                index,
                case["p99_ms_mean"],
                color="#228833",
                hatch=None if case["evidence_complete"] else "//",
            )
        else:
            axes["latency"].text(index, 0, "missing", ha="center", va="bottom")
        labelled = False
        for run in case["runs"]:
            resource = run.get("resources") or {}
            timeline = resource.get("timeline", [])
            if timeline:
                axes["lag"].plot(
                    [row["seconds"] for row in timeline],
                    [row["total_lag"] for row in timeline],
                    label=name if not labelled else None,
                    alpha=0.65,
                    linestyle="-" if run["valid"] else "--",
                )
                labelled = True
    for name in ("goodput", "latency"):
        axes[name].set_xticks(range(len(labels)), labels, rotation=20, ha="right")
        axes[name].grid(axis="y", alpha=0.2)
    axes["goodput"].set_ylabel("Deadline-valid predictions/s")
    axes["goodput"].set_title("Run means and Student-t 95% intervals; points show all runs")
    axes["latency"].set_ylabel("Mean of per-run p99 latency (ms; not pooled p99)")
    slo = _finite(report["study_config"].get("common", {}).get("ttl_ms"))
    if slo is not None:
        axes["latency"].axhline(
            slo, color="#CC3311", linestyle="--", label=f"Declared deadline: {slo:g} ms"
        )
        axes["latency"].legend()
    axes["lag"].set_xlabel("Seconds from measurement start")
    axes["lag"].set_ylabel("Sampled total committed input lag")
    axes["lag"].set_title("Complete in-window samples; each line is one run")
    handles, _ = axes["lag"].get_legend_handles_labels()
    if handles:
        axes["lag"].legend()
    else:
        axes["lag"].text(
            0.5,
            0.5,
            "No complete in-window lag samples",
            transform=axes["lag"].transAxes,
            ha="center",
        )
    for name, figure in figures.items():
        FigureCanvasAgg(figure)
        for extension in ("svg", "png"):
            figure.savefig(output / f"{name}.{extension}", dpi=180)
    return paths
