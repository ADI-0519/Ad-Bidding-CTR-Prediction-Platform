"""Local Kafka experiment supervision and resource evidence, not a benchmark stub."""

import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from hashlib import sha256
from math import isfinite
from pathlib import Path
from uuid import uuid4

import confluent_kafka
import psutil
from confluent_kafka import Consumer, ConsumerGroupState, TopicPartition
from confluent_kafka.admin import AdminClient, OffsetSpec

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.benchmark import (
    run_benchmark,
    validate_limits,
    validate_source_encoding_mode,
    validate_source_poll_tail_ns,
)
from ctr_platform.environment_ledger import (
    parse_cpu_ids as _parse_cpu_ids,
)
from ctr_platform.environment_ledger import (
    validate_broker_environment,
    validate_native_actual,
    validate_native_declared,
)
from ctr_platform.kafka import TopicSet, connection_settings, consumer_settings, create_topics
from ctr_platform.resource_observer import (
    FatalResourceObserverCleanupError,
    ProcessIdentity,
    ProcessResourceMonitor,
    _copy_cpu_mask,
    _copy_worker_masks,
    validate_resource_monitor_mode,
)
from ctr_platform.sampling import _json
from ctr_platform.trace_io import validate_audit_buffer_bytes, validate_writer_mode
from ctr_platform.worker import WorkerConfig

READINESS_TIMEOUT_S = 30
SHUTDOWN_TIMEOUT_S = 10
PARTITIONS = 12
LAG_SAMPLE_BUDGET_NS = 2_000_000_000


def _is_linux() -> bool:
    return sys.platform.startswith("linux")


def _effective_cpuset() -> str:
    return Path("/sys/fs/cgroup/cpuset.cpus.effective").read_text(encoding="ascii").strip()


def _reference_cpu_budget(original: list[int] | None) -> dict:
    report = {
        "available_ids": original,
        "declared_ids": None,
        "effective_cgroup_ids": None,
        "scope": "original process affinity; no reference-budget widening",
    }
    declared = os.environ.get("CTR_REFERENCE_CPU_IDS")
    if not _is_linux() or declared is None:
        return report
    ids, effective = _parse_cpu_ids(declared), _parse_cpu_ids(_effective_cpuset())
    if not set(ids) <= set(effective):
        raise ValueError("declared reference CPU budget exceeds the actual cgroup cpuset")
    if not original or not set(original) <= set(ids):
        raise ValueError("original parent affinity is outside the declared reference CPU budget")
    return {
        "available_ids": ids,
        "declared_ids": ids,
        "effective_cgroup_ids": effective,
        "scope": "Linux explicit reference declaration verified against cgroup-v2 effective cpuset; not exclusive host reservation",
    }


def _thread_ids(pid: int) -> set[int]:
    return {
        int(path.name)
        for path in Path(f"/proc/{pid}/task").iterdir()
        if path.name.isascii() and path.name.isdecimal() and int(path.name) > 0
    }


def _verify_thread_affinity(process, expected: list[int]) -> dict:
    """Require a stable complete live-TID snapshot, without repairing bad masks."""
    if not expected:
        raise RuntimeError("Linux TID affinity requires an explicit effective mask")
    for _ in range(3):
        before = _thread_ids(process.pid)
        if not before:
            raise RuntimeError("source/worker has no live TIDs to verify")
        observed = {}
        for tid in sorted(before):
            try:
                observed[str(tid)] = sorted(os.sched_getaffinity(tid))
            except ProcessLookupError:
                continue
        after = _thread_ids(process.pid)
        if before != after or set(map(int, observed)) != after:
            continue
        if any(set(mask) != set(expected) for mask in observed.values()):
            raise RuntimeError(f"live TID affinity mismatch for process {process.pid}")
        return {
            "pid": process.pid,
            "expected_mask": list(expected),
            "tids": observed,
            "scope": "stable readiness snapshot; later threads inherit their creating thread mask",
        }
    raise RuntimeError("could not obtain a stable complete live-TID affinity snapshot")


def _read_broker_environment(
    path: Path | None, bootstrap_servers: str
) -> tuple[dict | None, str | None]:
    if path is None:
        return None, None
    path = Path(path)
    if path.stat().st_size > 4_194_304:
        raise ValueError("broker environment evidence exceeds 4 MiB")
    raw = path.read_bytes()
    if len(raw) > 4_194_304:
        raise ValueError("broker environment evidence exceeds 4 MiB")
    evidence = _json(raw)
    validate_broker_environment(evidence, bootstrap_servers)
    return evidence, sha256(raw).hexdigest()


def _cpu_mask(values: list[int] | None, available: list[int] | None, name: str) -> list[int] | None:
    if values is None:
        return None
    if not isinstance(values, list) or not values:
        raise ValueError(f"{name} must be a nonempty list")
    if any(type(value) is not int or value < 0 for value in values) or len(set(values)) != len(
        values
    ):
        raise ValueError(f"{name} requires distinct nonnegative integer CPU IDs")
    if available is None or not set(values) <= set(available):
        raise ValueError(f"{name} contains CPUs outside the verified available CPU budget")
    return list(values)


def _source_snapshot() -> dict:
    root = Path(__file__).resolve().parents[1]
    paths = sorted((root / "ctr_platform").glob("*.py"))
    paths += [root / name for name in ("pyproject.toml", "uv.lock") if (root / name).exists()]
    files = {path.relative_to(root).as_posix(): file_sha256(path) for path in paths}
    return {"files": files, "sha256": sha256(canonical_json(files)).hexdigest()}


def _runtime() -> dict:
    packages = {}
    for name in ("confluent-kafka", "numpy", "scipy", "scikit-learn", "xgboost", "psutil"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {
        "python": sys.version,
        "executable": sys.executable,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "logical_cpus": psutil.cpu_count(),
        "physical_cpus_reported": psutil.cpu_count(logical=False),
        "ram_bytes": psutil.virtual_memory().total,
        "packages": packages,
        "librdkafka": confluent_kafka.libversion()[0],
    }


def _wait_for_ready(bootstrap: str, group: str, children: list, ready_files: list[Path]) -> dict:
    admin = AdminClient(connection_settings(bootstrap))
    deadline = time.monotonic() + READINESS_TIMEOUT_S
    last_error = None
    while time.monotonic() < deadline:
        for child in children:
            if child.poll() is not None:
                raise RuntimeError(
                    f"worker {child.pid} exited before readiness: {child.returncode}"
                )
        if all(path.exists() for path in ready_files):
            try:
                timeout = min(2, max(0.05, deadline - time.monotonic()))
                description = admin.describe_consumer_groups([group], request_timeout=timeout)[
                    group
                ].result(timeout=timeout)
                if description.state == ConsumerGroupState.STABLE and len(
                    description.members
                ) == len(children):
                    assignments = [
                        {
                            "member_id": member.member_id,
                            "client_id": member.client_id,
                            "partitions": [
                                [item.topic, item.partition]
                                for item in member.assignment.topic_partitions
                            ],
                        }
                        for member in description.members
                    ]
                    return {
                        "state": "STABLE",
                        "members": len(description.members),
                        "assignments": assignments,
                    }
            except Exception as error:
                last_error = f"{type(error).__name__}: {error}"
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
    raise TimeoutError(
        f"worker group did not stabilize within {READINESS_TIMEOUT_S}s: {last_error}"
    )


def _process_sample(process: psutil.Process) -> dict:
    if not process.is_running():
        raise psutil.NoSuchProcess(process.pid)
    cpu = process.cpu_times()
    return {
        "pid": process.pid,
        "rss_bytes": process.memory_info().rss,
        "cpu_seconds": float(cpu.user + cpu.system),
        "threads": process.num_threads(),
    }


def _verified_worker(launcher, launcher_handle, ready_file: Path, expected_bundle: str, topic: str):
    """Read a worker identity, but trust only a proven launched process tree."""
    ready = json.loads(ready_file.read_text(encoding="utf-8"))
    if not isinstance(ready, dict) or set(ready) != {"pid", "bundle_id", "assignment"}:
        raise ValueError("worker readiness has unexpected fields")
    pid = ready["pid"]
    if type(pid) is not int or pid <= 0:
        raise ValueError("worker readiness PID must be a positive integer")
    if ready["bundle_id"] != expected_bundle:
        raise ValueError("worker readiness bundle differs from the requested manifest")
    assignments = ready["assignment"]
    if not isinstance(assignments, list) or len(assignments) > PARTITIONS:
        raise ValueError("worker readiness assignment must be a bounded list")
    seen = set()
    for item in assignments:
        if (
            not isinstance(item, list)
            or len(item) != 2
            or item[0] != topic
            or type(item[1]) is not int
            or not 0 <= item[1] < PARTITIONS
        ):
            raise ValueError("worker readiness has an invalid input assignment")
        if item[1] in seen:
            raise ValueError("worker readiness repeats a partition")
        seen.add(item[1])
    actual = launcher_handle if pid == launcher.pid else psutil.Process(pid)
    if not actual.is_running():
        raise ValueError("actual worker is no longer running")
    if pid != launcher.pid and not any(
        ancestor.pid == launcher.pid and ancestor.create_time() == launcher_handle.create_time()
        for ancestor in actual.parents()
    ):
        raise ValueError("readiness PID is not an owned launcher descendant")
    return actual, ready


def _fresh_lag_snapshot(observer, admin, topic: str, *, clock_ns=time.perf_counter_ns) -> dict:
    """Fresh offset queries sharing one deadline; never join or fetch messages.

    Low/high/coordinator responses are not an atomic broker snapshot. Exact
    partition matches and the whole-query time span remain part of the evidence.
    """
    started = clock_ns()
    deadline = started + LAG_SAMPLE_BUDGET_NS
    expected = {(topic, part) for part in range(PARTITIONS)}

    def remaining() -> float:
        budget = deadline - clock_ns()
        if budget <= 0:
            raise TimeoutError("lag sample exceeded its shared two-second deadline")
        return budget / 1e9

    def coordinates(values, label: str) -> dict:
        indexed = {}
        for position, value in values:
            key = (position.topic, position.partition)
            if type(position.partition) is not int or key not in expected or key in indexed:
                raise ValueError(f"{label} has invalid or repeated partition coordinates")
            indexed[key] = value
        if set(indexed) != expected:
            raise ValueError(f"{label} omitted requested partition coordinates")
        return indexed

    requested = [TopicPartition(topic, part) for part in range(PARTITIONS)]
    committed = coordinates(
        ((item, item) for item in observer.committed(requested, timeout=remaining())),
        "committed offsets",
    )
    for item in committed.values():
        if item.error is not None:
            raise RuntimeError(f"lag committed partition error: {item.error}")
        if type(item.offset) is not int:
            raise ValueError("committed partition offset must be an integer")
    low_futures = admin.list_offsets(
        {item: OffsetSpec.earliest() for item in requested}, request_timeout=remaining()
    )
    high_futures = admin.list_offsets(
        {item: OffsetSpec.latest() for item in requested}, request_timeout=remaining()
    )
    lows = coordinates(low_futures.items(), "earliest offsets")
    highs = coordinates(high_futures.items(), "latest offsets")
    low_offsets = {key: future.result(timeout=remaining()).offset for key, future in lows.items()}
    high_offsets = {key: future.result(timeout=remaining()).offset for key, future in highs.items()}
    lag = []
    for key in sorted(expected):
        low, high, position = low_offsets[key], high_offsets[key], committed[key].offset
        if (
            type(low) is not int
            or type(high) is not int
            or not 0 <= low <= high
            or position >= 0
            and position > high
        ):
            raise ValueError("inconsistent partition low/high/committed offsets")
        lag.append(
            {
                "partition": key[1],
                "low": low,
                "high": high,
                "committed": position if position >= 0 else None,
                "lag": high - max(low, position),
            }
        )
    finished = clock_ns()
    if finished > deadline:
        raise TimeoutError("lag sample exceeded its shared two-second deadline")
    return {
        "partitions": lag,
        "total_committed_lag": sum(item["lag"] for item in lag),
        "lag_sample_complete": True,
        "lag_query_started_monotonic_ns": started,
        "lag_query_completed_monotonic_ns": finished,
        "lag_query_span_ns": finished - started,
        "lag_query_budget_ns": LAG_SAMPLE_BUDGET_NS,
        "lag_query_method": "fresh_admin_earliest_latest_and_committed",
        "lag_snapshot_atomic": False,
    }


class _ResourceMonitor:
    """One bounded, unsubscribed lag observer plus process snapshots."""

    def __init__(
        self,
        path: Path,
        bootstrap: str,
        group: str,
        topic: str,
        worker_processes: list,
        parent,
        *,
        observer_process=None,
        expected_source_mask=None,
        expected_worker_masks=None,
        expected_observer_mask=None,
    ):
        self.path, self.bootstrap, self.group, self.topic = path, bootstrap, group, topic
        self.worker_processes, self.parent = worker_processes, parent
        self.observer_process = observer_process
        self.expected_source_mask = _copy_cpu_mask(expected_source_mask, "expected_source_mask")
        self.expected_worker_masks = _copy_worker_masks(
            expected_worker_masks, len(worker_processes)
        )
        self.expected_observer_mask = _copy_cpu_mask(
            expected_observer_mask, "expected_observer_mask"
        )
        self.errors: list[str] = []
        self.sample_count = 0
        self.complete_lag_samples = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="experiment-resource-monitor", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def finish(self) -> None:
        self._stop.set()
        self._thread.join(timeout=6)
        if self._thread.is_alive():
            raise FatalResourceObserverCleanupError(
                "resource monitor did not stop within its bound"
            )

    def _sample_process(self, process, expected_mask, placement_errors):
        sample = _process_sample(process)
        if expected_mask is None:
            return sample
        sample["expected_cpu_affinity"] = list(expected_mask)
        sample["cpu_affinity"] = None
        sample["affinity_matches_expected"] = False
        try:
            sample["cpu_affinity"] = process.cpu_affinity()
            sample["affinity_matches_expected"] = set(sample["cpu_affinity"]) == set(expected_mask)
            message = (
                f"process {process.pid} CPU affinity mismatch: "
                f"expected {expected_mask}, observed {sample['cpu_affinity']}"
            )
        except Exception as error:
            message = (
                f"process {process.pid} CPU affinity unreadable: {type(error).__name__}: {error}"
            )
        if not sample["affinity_matches_expected"]:
            placement_errors.append(message)
            if len(self.errors) < 100:
                self.errors.append(message)
        return sample

    def _run(self) -> None:
        observer = None
        try:
            settings = consumer_settings(
                self.bootstrap, self.group, client_id=f"lag-observer-{uuid4().hex[:8]}"
            )
            settings["socket.timeout.ms"] = 1500
            observer = Consumer(settings)
            # No subscribe/assign/poll: committed/watermark queries never join the group.
            admin = AdminClient(connection_settings(self.bootstrap))
            handles = self.worker_processes
            with self.path.open("xb") as trace:
                while not self._stop.is_set():
                    started = time.monotonic()
                    sample = {"epoch_ns": time.time_ns(), "monotonic_ns": time.perf_counter_ns()}
                    placement_errors = []
                    try:
                        sample["source"] = self._sample_process(
                            self.parent, self.expected_source_mask, placement_errors
                        )
                        sample["workers"] = [
                            self._sample_process(
                                handle,
                                self.expected_worker_masks[index]
                                if self.expected_worker_masks is not None
                                else None,
                                placement_errors,
                            )
                            for index, handle in enumerate(handles)
                        ]
                        if self.observer_process is not None:
                            sample["observer"] = self._sample_process(
                                self.observer_process, self.expected_observer_mask, placement_errors
                            )
                        sample.update(_fresh_lag_snapshot(observer, admin, self.topic))
                    except Exception as error:
                        message = f"{type(error).__name__}: {error}"
                        sample["error"] = message
                        sample["lag_sample_complete"] = False
                        if len(self.errors) < 100:
                            self.errors.append(message)
                    if placement_errors:
                        sample["placement_mismatches"] = placement_errors
                    trace.write(canonical_json(sample) + b"\n")
                    trace.flush()
                    self.sample_count += 1
                    if sample.get("lag_sample_complete") and "error" not in sample:
                        self.complete_lag_samples += 1
                    self._stop.wait(max(0, 1 - (time.monotonic() - started)))
        except Exception as error:
            self.errors.append(f"monitor failed: {type(error).__name__}: {error}")
        finally:
            if observer is not None:
                observer.close()


def _stop_children(
    children: list, stop_file: Path, *, worker_processes: list | None = None
) -> list[str]:
    errors = []
    # Verified actual workers remain owned even if their redirector exits. Also
    # capture live descendants of our launchers before a forced cleanup, so a
    # slow pre-readiness interpreter is not orphaned when its launcher is killed.
    owned = {child.pid: child for child in children}
    for process in worker_processes or []:
        owned.setdefault(process.pid, process)
    for child in children:
        if child.poll() is not None:
            continue
        try:
            for descendant in psutil.Process(child.pid).children(recursive=True):
                owned.setdefault(descendant.pid, descendant)
        except psutil.NoSuchProcess:
            pass
        except Exception as error:
            errors.append(f"worker {child.pid} descendant lookup failed: {error}")
    try:
        stop_file.write_text("stop\n", encoding="utf-8")
    except OSError as error:
        errors.append(f"graceful stop marker failed: {error}")
    deadline = time.monotonic() + SHUTDOWN_TIMEOUT_S
    stubborn = []
    for child in owned.values():
        try:
            child.wait(timeout=max(0, deadline - time.monotonic()))
        except (subprocess.TimeoutExpired, psutil.TimeoutExpired):
            stubborn.append(child)
        except psutil.NoSuchProcess:
            pass
        except Exception as error:
            errors.append(f"worker {child.pid} wait failed: {error}")
            stubborn.append(child)
    for child in stubborn:
        errors.append(f"worker {child.pid} exceeded graceful shutdown budget")
        try:
            child.terminate()
        except Exception as error:
            errors.append(f"worker {child.pid} terminate failed: {error}")
    deadline = time.monotonic() + 3
    for child in stubborn:
        try:
            child.wait(timeout=max(0, deadline - time.monotonic()))
        except (subprocess.TimeoutExpired, psutil.TimeoutExpired):
            try:
                child.kill()
            except Exception as error:
                errors.append(f"worker {child.pid} kill failed: {error}")
        except Exception as error:
            errors.append(f"worker {child.pid} termination wait failed: {error}")
            try:
                child.kill()
            except Exception as kill_error:
                errors.append(f"worker {child.pid} kill failed: {kill_error}")
    deadline = time.monotonic() + 3
    for child in stubborn:
        try:
            child.wait(timeout=max(0, deadline - time.monotonic()))
        except (subprocess.TimeoutExpired, psutil.TimeoutExpired):
            errors.append(f"worker {child.pid} survived forced shutdown")
        except Exception as error:
            errors.append(f"worker {child.pid} final wait failed: {error}")
    return errors


def _inspect_worker_diagnostics(
    path: Path, *, pid: int, bundle_id: str, require_native_stats: bool
) -> dict:
    """Stream closed diagnostic evidence; existence alone cannot prove coverage."""
    report = {
        "path": str(path),
        "pid": pid,
        "bundle_id": bundle_id,
        "valid": False,
        "scan_complete": False,
        "records": 0,
        "committed_batches": 0,
        "consumed_count": 0,
        "native_counts": {"producer": 0, "consumer": 0},
        "native_callback_range_ns": {},
        "errors": [],
        "scope": "structural stream coverage; not proof of every nominal statistics interval",
    }
    previous_sequence = 0
    line_number = 0

    def integer(value, name: str, minimum: int = 0) -> int:
        if type(value) is not int or value < minimum:
            raise ValueError(f"{name} must be an integer >= {minimum}")
        return value

    def unique(pairs):
        row = {}
        for key, value in pairs:
            if key in row:
                raise ValueError("duplicate diagnostic JSON key")
            row[key] = value
        return row

    def nonfinite(_constant):
        raise ValueError("nonfinite diagnostic JSON constant")

    try:
        with Path(path).open("rb") as source:
            while raw := source.readline(1_048_577):
                line_number += 1
                if len(raw) > 1_048_576 or not raw.endswith(b"\n"):
                    raise ValueError("oversized or incomplete diagnostic line")
                row = json.loads(raw, object_pairs_hook=unique, parse_constant=nonfinite)
                if (
                    not isinstance(row, dict)
                    or type(row.get("diagnostics_version")) is not int
                    or row["diagnostics_version"] != 1
                ):
                    raise ValueError("unsupported diagnostic record version")
                if (
                    type(row.get("pid")) is not int
                    or row["pid"] != pid
                    or row.get("bundle_id") != bundle_id
                ):
                    raise ValueError("diagnostic PID/bundle differs from verified worker")
                stack = [row]
                while stack:
                    value = stack.pop()
                    if isinstance(value, dict):
                        for name, child in value.items():
                            if type(child) is float and not isfinite(child):
                                raise ValueError("nonfinite diagnostic numeric value")
                            if name.endswith("_omitted") and integer(child, name) != 0:
                                raise ValueError(
                                    "explicit diagnostic omissions prevent complete coverage"
                                )
                            if isinstance(child, (dict, list)):
                                stack.append(child)
                    elif isinstance(value, list):
                        stack.extend(child for child in value if isinstance(child, (dict, list)))
                report["records"] += 1
                if row.get("kind") == "worker_batch":
                    sequence = integer(row.get("batch_sequence"), "batch sequence", 1)
                    if (
                        sequence != previous_sequence + 1
                        or row.get("batch_id") != f"{pid}:{sequence}"
                    ):
                        raise ValueError("missing, repeated or reordered diagnostic batch sequence")
                    previous_sequence = sequence
                    consumed = integer(row.get("consumed_count"), "consumed count", 1)
                    if consumed > 1024 or row.get("status") != "committed":
                        raise ValueError("diagnostic batch is failed, uncommitted or oversized")
                    consume_start = integer(row.get("consume_start_ns"), "consume start")
                    consume_end = integer(row.get("consume_return_ns"), "consume return")
                    consume_elapsed = integer(row.get("consume_duration_ns"), "consume duration")
                    if (
                        consume_end < consume_start
                        or consume_elapsed != consume_end - consume_start
                    ):
                        raise ValueError("diagnostic consume boundaries are inconsistent")
                    outcomes = row.get("outcomes")
                    if (
                        not isinstance(outcomes, dict)
                        or integer(outcomes.get("consumed"), "outcome consumed") != consumed
                    ):
                        raise ValueError("diagnostic consumed/outcome mismatch")
                    parts = [
                        integer(outcomes.get(name), name)
                        for name in ("scored", "expired", "invalid", "dead_lettered")
                    ]
                    if sum(parts) != consumed:
                        raise ValueError("diagnostic outcome conservation failed")
                    prediction, callbacks, stages = (
                        row.get("prediction"),
                        row.get("delivery_callbacks"),
                        row.get("stages"),
                    )
                    if (
                        not all(
                            isinstance(value, dict) for value in (prediction, callbacks, stages)
                        )
                        or "commit" not in stages
                    ):
                        raise ValueError("diagnostic prediction/callback/commit stages missing")
                    if integer(prediction.get("row_count"), "predicted rows") != parts[0]:
                        raise ValueError("diagnostic prediction count differs from scored outcomes")
                    calls = integer(prediction.get("call_count"), "prediction calls")
                    for name in (
                        "transform_total_ns",
                        "model_call_total_ns",
                        "postprocess_total_ns",
                    ):
                        integer(prediction.get(name), name)
                    if (parts[0] == 0 and calls != 0) or (
                        parts[0] > 0 and not 1 <= calls <= parts[0]
                    ):
                        raise ValueError("diagnostic scoring group counts are inconsistent")
                    if (
                        integer(callbacks.get("count"), "delivery callbacks") != consumed
                        or integer(callbacks.get("error_count"), "delivery callback errors") != 0
                    ):
                        raise ValueError("diagnostic delivery callback conservation failed")
                    for name, span in stages.items():
                        if not isinstance(span, dict):
                            raise ValueError("diagnostic stage must be an object")
                        integer(span.get("count"), f"{name} count", 1)
                        start = integer(span.get("first_start_ns"), f"{name} start")
                        end = integer(span.get("last_end_ns"), f"{name} end")
                        elapsed = integer(span.get("total_ns"), f"{name} duration")
                        if end < start or elapsed > end - start:
                            raise ValueError("diagnostic stage boundaries are inconsistent")
                    first_ack = integer(
                        callbacks.get("first_observed_ns"), "first delivery callback"
                    )
                    last_ack = integer(callbacks.get("last_observed_ns"), "last delivery callback")
                    if (
                        not consume_end
                        <= first_ack
                        <= last_ack
                        <= stages["commit"]["first_start_ns"]
                    ):
                        raise ValueError("diagnostic delivery observations do not precede commit")
                    report["committed_batches"] += 1
                    report["consumed_count"] += consumed
                elif row.get("kind") == "native_stats":
                    role = row.get("client_role")
                    if role not in report["native_counts"]:
                        raise ValueError("unknown native diagnostic client role")
                    client = row.get("client")
                    if (
                        not isinstance(client, dict)
                        or not isinstance(client.get("name"), str)
                        or not client["name"].strip()
                        or client.get("type") != role
                    ):
                        raise ValueError("native diagnostic client identity/type is missing")
                    integer(row.get("native_snapshot_monotonic_us"), "native snapshot timestamp")
                    if not isinstance(row.get("brokers"), dict) or not isinstance(
                        row.get("partition_totals"), dict
                    ):
                        raise ValueError("native diagnostic broker/partition fields are missing")
                    integer(row.get("brokers_omitted"), "brokers omitted")
                    integer(row["partition_totals"].get("partitions_omitted"), "partitions omitted")
                    observed = integer(
                        row.get("callback_observed_ns"), "native callback observation"
                    )
                    stamps = report["native_callback_range_ns"].setdefault(
                        role, {"first": observed, "last": observed}
                    )
                    if observed < stamps["last"]:
                        raise ValueError("native callback observations ran backwards")
                    stamps["last"] = observed
                    report["native_counts"][role] += 1
                else:
                    raise ValueError("unknown diagnostic record kind")
            report["scan_complete"] = True
    except (OSError, ValueError, TypeError, RecursionError, KeyError) as error:
        report["errors"].append(f"line {line_number}: {type(error).__name__}: {error}")
    if not report["committed_batches"]:
        report["errors"].append("no nonempty committed diagnostic batches")
    if require_native_stats and any(count == 0 for count in report["native_counts"].values()):
        report["errors"].append("native producer and consumer statistics are both required")
    report["valid"] = report["scan_complete"] and not report["errors"]
    return report


def run_experiment(
    data: Path | str,
    bundle_path: Path | str,
    output_dir: Path | str,
    *,
    bootstrap_servers: str = "127.0.0.1:9092",
    workers: int = 1,
    batch_size: int = 64,
    batch_wait_ms: float = 5,
    scoring_mode: str = "vectorized",
    rate: int = 2000,
    warmup_seconds: float = 3,
    measure_seconds: float = 10,
    drain_seconds: float = 5,
    ttl_ms: float = 250,
    worker_cpu_ids: list[int] | None = None,
    source_cpu_ids: list[int] | None = None,
    max_records: int = 1_000_000,
    audit_writer_mode: str = "shared",
    audit_buffer_bytes: int = 8192,
    broker_environment_path: Path | None = None,
    source_encoding_mode: str = "per_record",
    resource_monitor_mode: str = "thread",
    source_poll_tail_ns: int = 0,
) -> dict:
    """Run separate real worker processes with reproducible local evidence."""
    data, bundle_path, output_dir = (
        Path(data).resolve(),
        Path(bundle_path).resolve(),
        Path(output_dir).resolve(),
    )
    if output_dir.exists():
        raise FileExistsError(f"experiment output exists: {output_dir}")
    if not data.is_file() or not bundle_path.is_dir():
        raise ValueError("data file and bundle directory must exist")
    if type(workers) is not int or not 1 <= workers <= PARTITIONS:
        raise ValueError("workers must be an integer within [1, 12]")
    validate_limits(rate, warmup_seconds, measure_seconds, drain_seconds, ttl_ms, max_records)
    validate_writer_mode(audit_writer_mode)
    validate_audit_buffer_bytes(audit_buffer_bytes)
    source_encoding_mode = validate_source_encoding_mode(source_encoding_mode)
    resource_monitor_mode = validate_resource_monitor_mode(resource_monitor_mode)
    source_poll_tail_ns = validate_source_poll_tail_ns(source_poll_tail_ns)
    prefix = f"experiment-{uuid4().hex[:16]}"
    topics = TopicSet.named(prefix)
    group = f"{prefix}-workers"
    WorkerConfig(
        bootstrap_servers,
        group,
        topics.input,
        topics.output,
        topics.dlq,
        batch_size,
        batch_wait_ms,
        scoring_mode=scoring_mode,
    )
    parent = psutil.Process(os.getpid())
    try:
        original_affinity = parent.cpu_affinity()
    except (AttributeError, NotImplementedError):
        original_affinity = None
    cpu_budget = _reference_cpu_budget(original_affinity)
    worker_mask = _cpu_mask(worker_cpu_ids, cpu_budget["available_ids"], "worker_cpu_ids")
    source_mask = _cpu_mask(source_cpu_ids, cpu_budget["available_ids"], "source_cpu_ids")
    linux = _is_linux()
    effective_worker_mask = worker_mask if worker_mask is not None else original_affinity
    taskset = shutil.which("taskset") if linux else None
    if linux and (not taskset or not effective_worker_mask):
        raise ValueError("Linux placement requires taskset and a known effective worker mask")
    broker_path = (
        Path(broker_environment_path).resolve() if broker_environment_path is not None else None
    )
    broker_evidence, broker_hash = _read_broker_environment(broker_path, bootstrap_servers)
    runtime_info = _runtime()
    validate_native_declared(
        broker_evidence,
        runtime_info,
        source_mask or original_affinity,
        effective_worker_mask,
    )
    manifest = json.loads((bundle_path / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("bundle manifest must be an object")
    expected_bundle = sha256(canonical_json(manifest)).hexdigest()
    snapshot = _source_snapshot()
    metadata = {
        "runtime": runtime_info,
        "source_tree": snapshot,
        "topic_prefix": prefix,
        "group_id": group,
        "partitions": PARTITIONS,
        "workers": [],
        "requested": {
            "bootstrap_servers": bootstrap_servers,
            "data": str(data),
            "bundle": str(bundle_path),
            "workers": workers,
            "batch_size": batch_size,
            "batch_wait_ms": batch_wait_ms,
            "scoring_mode": scoring_mode,
            "rate": rate,
            "warmup_seconds": warmup_seconds,
            "measure_seconds": measure_seconds,
            "drain_seconds": drain_seconds,
            "ttl_ms": ttl_ms,
            "max_records": max_records,
            "audit_writer_mode": audit_writer_mode,
            "audit_buffer_bytes": audit_buffer_bytes,
            "source_encoding_mode": source_encoding_mode,
            "resource_monitor_mode": resource_monitor_mode,
            "source_poll_tail_ns": source_poll_tail_ns,
            "worker_cpu_ids": worker_mask,
            "source_cpu_ids": source_mask,
        },
        "source_affinity_before": original_affinity,
        "cpu_budget": cpu_budget,
        "source_thread_affinity": None,
        "broker_environment_path": str(broker_path) if broker_path is not None else None,
        "broker_environment_sha256": broker_hash,
        "broker_environment": broker_evidence,
        "topology_notes": [
            "one local RF=1 development broker; no host/AZ resilience claim",
            "CPU IDs are logical, not inferred physical cores",
            "all workers share the same requested mask",
            "actual worker PID verified as launcher/descendant and pinned after readiness, before measurement",
            "launcher PID may be a Windows venv redirector, not the model-scoring process",
            "source affinity cannot retroactively certify pre-existing thread placement on every OS",
            "broker/container limits must be recorded separately; no container CLI inspected here",
        ],
    }
    output_dir.mkdir(parents=True)
    children, logs, ready_files, launcher_handles = [], [], [], []
    actual_workers = {}
    stop_file = output_dir / "stop"
    monitor = None
    failure = None
    summary = None
    cleanup_errors = []
    runtime_closed = False

    def record_cleanup_error(stage: str, error: BaseException) -> None:
        nonlocal failure
        try:
            description = str(error)
        except BaseException:
            description = "<error message unavailable>"
        cleanup_errors.append(f"{stage}: {type(error).__name__}: {description}")
        if not isinstance(error, Exception) and (failure is None or isinstance(failure, Exception)):
            if failure is not None:
                error.__cause__ = failure
            failure = error

    def close_runtime(*, abort_fatal=False):
        """One cleanup path, before untimed analysis or from any failing finally."""
        nonlocal runtime_closed
        if runtime_closed:
            return
        runtime_closed = True
        metadata["runtime_closure_started_monotonic_ns"] = time.perf_counter_ns()
        if monitor is not None:
            try:
                monitor.finish()
            except BaseException as error:
                record_cleanup_error("monitor shutdown", error)
        try:
            cleanup_errors.extend(
                _stop_children(children, stop_file, worker_processes=list(actual_workers.values()))
            )
        except BaseException as error:
            record_cleanup_error("worker shutdown", error)
        for log in logs:
            try:
                log.close()
            except BaseException as error:
                record_cleanup_error("worker log close", error)
        metadata["runtime_closure_finished_monotonic_ns"] = time.perf_counter_ns()
        if abort_fatal and failure is not None and not isinstance(failure, Exception):
            raise failure

    try:
        create_topics(bootstrap_servers, topics, partitions=PARTITIONS)
        for index in range(workers):
            ready = output_dir / f"worker-{index}.ready.json"
            log = (output_dir / f"worker-{index}.log").open("xb")
            logs.append(log)
            command = [
                sys.executable,
                "-m",
                "ctr_platform",
                "worker",
                "--bundle",
                str(bundle_path),
                "--bootstrap",
                bootstrap_servers,
                "--topic-prefix",
                prefix,
                "--group-id",
                group,
                "--batch-size",
                str(batch_size),
                "--batch-wait-ms",
                str(batch_wait_ms),
                "--scoring-mode",
                scoring_mode,
                "--ready-file",
                str(ready),
                "--stop-file",
                str(stop_file),
                "--diagnostics-file",
                str(output_dir / f"worker-{index}-telemetry.jsonl"),
            ]
            if linux:
                command = [
                    taskset,
                    "--cpu-list",
                    ",".join(map(str, effective_worker_mask)),
                    *command,
                ]
            environment = dict(os.environ)
            environment.update(
                {"OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
            )
            child = subprocess.Popen(
                command,
                cwd=Path(__file__).resolve().parents[1],
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            children.append(child)
            ready_files.append(ready)
            handle = psutil.Process(child.pid)
            launcher_handles.append(handle)
            if worker_mask is not None:
                handle.cpu_affinity(worker_mask)
            observed_affinity = handle.cpu_affinity() if original_affinity is not None else None
            if worker_mask is not None and set(observed_affinity) != set(worker_mask):
                raise RuntimeError(f"worker {child.pid} did not retain its requested CPU mask")
            metadata["workers"].append(
                {
                    "launcher_pid": child.pid,
                    "launcher_created_at": handle.create_time(),
                    "pid": None,
                    "command": command,
                    "diagnostics_file": str(output_dir / f"worker-{index}-telemetry.jsonl"),
                    "launcher_affinity": observed_affinity,
                    "native_thread_env": {
                        name: environment[name]
                        for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
                    },
                }
            )
        # Spawn before narrowing the parent so unspecified worker masks do not
        # accidentally inherit a source-only CPU allocation.
        if source_mask is not None:
            parent.cpu_affinity(source_mask)
        metadata["source_affinity_during"] = (
            parent.cpu_affinity() if original_affinity is not None else None
        )
        if source_mask is not None and set(metadata["source_affinity_during"]) != set(source_mask):
            raise RuntimeError("source did not retain its requested CPU mask")
        metadata["ready_group"] = _wait_for_ready(bootstrap_servers, group, children, ready_files)
        for index, (child, launcher_handle, ready_file) in enumerate(
            zip(children, launcher_handles, ready_files, strict=True)
        ):
            actual, ready = _verified_worker(
                child, launcher_handle, ready_file, expected_bundle, topics.input
            )
            actual_workers[child.pid] = actual
            record = metadata["workers"][index]
            record.update(
                {
                    "pid": actual.pid,
                    "actual_created_at": actual.create_time(),
                    "bundle_id": ready["bundle_id"],
                    "initial_ready_assignment": ready["assignment"],
                }
            )
            if worker_mask is not None:
                actual.cpu_affinity(worker_mask)
            affinity = actual.cpu_affinity() if original_affinity is not None else None
            if worker_mask is not None and set(affinity) != set(worker_mask):
                raise RuntimeError(f"actual worker {actual.pid} did not retain its CPU mask")
            record["affinity"] = affinity
            if linux:
                record["thread_affinity"] = _verify_thread_affinity(actual, effective_worker_mask)
                record["preimport_affinity_method"] = "taskset before Python exec"
        if linux:
            metadata["source_thread_affinity"] = _verify_thread_affinity(
                parent, source_mask or original_affinity
            )
        write_json(output_dir / "configuration.json", metadata)
        monitor_expectations = {
            "expected_source_mask": metadata["source_affinity_during"]
            if source_mask is not None
            else None,
            "expected_worker_masks": [record["affinity"] for record in metadata["workers"]]
            if worker_mask is not None
            else None,
        }
        if resource_monitor_mode == "process":
            monitor = ProcessResourceMonitor(
                output_dir / "resources.jsonl",
                bootstrap_servers,
                group,
                topics.input,
                [
                    ProcessIdentity(handle.pid, handle.create_time())
                    for handle in actual_workers.values()
                ],
                ProcessIdentity(parent.pid, parent.create_time()),
                source_mask=source_mask or original_affinity,
                **monitor_expectations,
            )
            metadata["resource_monitor"] = monitor.metadata
        else:
            monitor = _ResourceMonitor(
                output_dir / "resources.jsonl",
                bootstrap_servers,
                group,
                topics.input,
                list(actual_workers.values()),
                parent,
                **monitor_expectations,
            )
        monitor.start()
        validate_native_actual(
            broker_evidence,
            metadata["source_affinity_during"],
            [record["affinity"] for record in metadata["workers"]],
            (monitor.metadata.get("affinity") or [])
            if resource_monitor_mode == "process"
            else None,
        )
        summary = run_benchmark(
            data,
            bundle_path,
            bootstrap_servers,
            topics.input,
            topics.output,
            output_dir / "measurement",
            rate=rate,
            warmup_seconds=warmup_seconds,
            measure_seconds=measure_seconds,
            drain_seconds=drain_seconds,
            ttl_ms=ttl_ms,
            max_records=max_records,
            audit_writer_mode=audit_writer_mode,
            audit_buffer_bytes=audit_buffer_bytes,
            source_encoding_mode=source_encoding_mode,
            source_poll_tail_ns=source_poll_tail_ns,
            on_capture_closed=lambda: close_runtime(abort_fatal=True),
        )
    except BaseException as error:
        failure = error
    finally:
        close_runtime()
        if original_affinity is not None:
            try:
                parent.cpu_affinity(original_affinity)
            except BaseException as error:
                record_cleanup_error("source affinity restore", error)
    if failure is not None and not isinstance(failure, Exception):
        # An unjoinable audit actor (or process interruption) must reach the
        # controller unchanged. Fallible reporting must not turn it into an
        # ordinary failed case that a study would recover from and continue.
        metadata["cleanup_errors"] = cleanup_errors
        try:
            write_json(
                output_dir / "failure.json",
                {
                    "error": f"{type(failure).__name__}: {failure}",
                    "phase": "fatal_after_cleanup_before_optional_inspection",
                    "experiment": metadata,
                },
            )
        except BaseException as reporting_error:
            try:
                failure.add_note(f"Failure reporting also failed: {type(reporting_error).__name__}")
            except BaseException:
                pass  # The original process-fatal exception remains authoritative.
        raise failure
    metadata["worker_exits"] = []
    for child in children:
        actual = actual_workers.get(child.pid)
        try:
            actual_exited = actual is not None and not actual.is_running()
        except Exception as error:
            actual_exited = False
            cleanup_errors.append(f"actual worker exit verification: {error}")
        metadata["worker_exits"].append(
            {
                "launcher_pid": child.pid,
                "pid": actual.pid if actual is not None else None,
                "returncode": child.poll(),
                "actual_exited": actual_exited,
            }
        )
    if any(
        item["returncode"] != 0 or not item["actual_exited"] for item in metadata["worker_exits"]
    ):
        cleanup_errors.append("one or more workers did not exit normally")
    metadata["cleanup_errors"] = cleanup_errors
    metadata["monitor_errors"] = list(monitor.errors) if monitor is not None else []
    metadata["resource_samples"] = monitor.sample_count if monitor is not None else 0
    metadata["complete_lag_samples"] = monitor.complete_lag_samples if monitor is not None else 0
    if resource_monitor_mode == "process":
        metadata["resource_monitor"] = (
            monitor.metadata
            if monitor is not None
            else {
                "mode": "process",
                "started": False,
                "cost_scope": "observer never constructed",
            }
        )
    else:
        metadata["resource_monitor"] = {
            "mode": "thread",
            "pid": parent.pid,
            "cost_scope": "included in source-process CPU/RSS, not an additive process",
        }
    metadata["source_tree_unchanged"] = snapshot == _source_snapshot()
    try:
        metadata["broker_environment_unchanged"] = (
            broker_path is None or file_sha256(broker_path) == broker_hash
        )
    except OSError:
        metadata["broker_environment_unchanged"] = False
    metadata["worker_diagnostics"] = [
        _inspect_worker_diagnostics(
            Path(record["diagnostics_file"]),
            pid=record["pid"],
            bundle_id=expected_bundle,
            require_native_stats=warmup_seconds + measure_seconds + drain_seconds > 1,
        )
        for record in metadata["workers"]
        if record["pid"] is not None
    ]
    metadata["worker_diagnostics_valid"] = len(metadata["worker_diagnostics"]) == workers and all(
        record["valid"] for record in metadata["worker_diagnostics"]
    )
    if failure is not None or cleanup_errors:
        write_json(
            output_dir / "failure.json",
            {
                "error": f"{type(failure).__name__}: {failure}" if failure else "cleanup failed",
                "experiment": metadata,
            },
        )
        if failure is not None:
            raise failure
        raise RuntimeError(f"experiment cleanup failed: {cleanup_errors}")
    combined = dict(summary)
    combined["experiment"] = metadata
    combined["claim_valid"] = bool(
        summary["claim_valid"]
        and not metadata["monitor_errors"]
        and metadata["resource_samples"] > 0
        and metadata["complete_lag_samples"] > 0
        and metadata["source_tree_unchanged"]
        and metadata["broker_environment_unchanged"]
        and metadata["worker_diagnostics_valid"]
        and all(item["returncode"] == 0 for item in metadata["worker_exits"])
    )
    write_json(output_dir / "experiment.json", combined)
    return combined
