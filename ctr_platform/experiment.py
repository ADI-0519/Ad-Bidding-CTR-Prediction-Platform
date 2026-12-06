"""Local Kafka experiment supervision and resource evidence, not a benchmark stub."""

import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import threading
import time
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import confluent_kafka
import psutil
from confluent_kafka import Consumer, ConsumerGroupState, TopicPartition
from confluent_kafka.admin import AdminClient

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.benchmark import run_benchmark, validate_limits
from ctr_platform.kafka import TopicSet, connection_settings, consumer_settings, create_topics
from ctr_platform.worker import WorkerConfig

READINESS_TIMEOUT_S = 30
SHUTDOWN_TIMEOUT_S = 10
PARTITIONS = 12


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
        raise ValueError(f"{name} contains CPUs unavailable to the original parent process")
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


class _ResourceMonitor:
    """One bounded, unsubscribed lag observer plus process snapshots."""

    def __init__(
        self, path: Path, bootstrap: str, group: str, topic: str, worker_processes: list, parent
    ):
        self.path, self.bootstrap, self.group, self.topic = path, bootstrap, group, topic
        self.worker_processes, self.parent = worker_processes, parent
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
            raise RuntimeError("resource monitor did not stop within its bound")

    def _run(self) -> None:
        observer = None
        try:
            settings = consumer_settings(
                self.bootstrap, self.group, client_id=f"lag-observer-{uuid4().hex[:8]}"
            )
            settings["socket.timeout.ms"] = 1500
            observer = Consumer(settings)
            # No subscribe/assign/poll: committed/watermark queries never join the group.
            positions = [TopicPartition(self.topic, partition) for partition in range(PARTITIONS)]
            handles = self.worker_processes
            with self.path.open("xb") as trace:
                while not self._stop.is_set():
                    started = time.monotonic()
                    sample = {"epoch_ns": time.time_ns(), "monotonic_ns": time.perf_counter_ns()}
                    try:
                        sample["source"] = _process_sample(self.parent)
                        sample["workers"] = [_process_sample(handle) for handle in handles]
                        committed = observer.committed(positions, timeout=0.5)
                        lag = []
                        for item in committed:
                            if self._stop.is_set():
                                break
                            if item.error is not None:
                                raise RuntimeError(f"lag offset error: {item.error}")
                            low, high = observer.get_watermark_offsets(
                                TopicPartition(item.topic, item.partition),
                                timeout=0.2,
                                cached=False,
                            )
                            committed_offset = item.offset if item.offset >= 0 else None
                            lag.append(
                                {
                                    "partition": item.partition,
                                    "low": low,
                                    "high": high,
                                    "committed": committed_offset,
                                    "lag": max(0, high - max(low, item.offset)),
                                }
                            )
                        sample["partitions"] = lag
                        sample["total_committed_lag"] = sum(item["lag"] for item in lag)
                        sample["lag_sample_complete"] = len(lag) == PARTITIONS
                    except Exception as error:
                        message = f"{type(error).__name__}: {error}"
                        sample["error"] = message
                        if len(self.errors) < 100:
                            self.errors.append(message)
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
    worker_mask = _cpu_mask(worker_cpu_ids, original_affinity, "worker_cpu_ids")
    source_mask = _cpu_mask(source_cpu_ids, original_affinity, "source_cpu_ids")
    manifest = json.loads((bundle_path / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("bundle manifest must be an object")
    expected_bundle = sha256(canonical_json(manifest)).hexdigest()
    snapshot = _source_snapshot()
    metadata = {
        "runtime": _runtime(),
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
            "worker_cpu_ids": worker_mask,
            "source_cpu_ids": source_mask,
        },
        "source_affinity_before": original_affinity,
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
        write_json(output_dir / "configuration.json", metadata)
        monitor = _ResourceMonitor(
            output_dir / "resources.jsonl",
            bootstrap_servers,
            group,
            topics.input,
            list(actual_workers.values()),
            parent,
        )
        monitor.start()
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
        )
    except BaseException as error:
        failure = error
    finally:
        if monitor is not None:
            try:
                monitor.finish()
            except Exception as error:
                cleanup_errors.append(f"monitor shutdown: {error}")
        try:
            cleanup_errors.extend(
                _stop_children(children, stop_file, worker_processes=list(actual_workers.values()))
            )
        except Exception as error:
            cleanup_errors.append(f"worker shutdown: {error}")
        for log in logs:
            try:
                log.close()
            except Exception as error:
                cleanup_errors.append(f"worker log close: {error}")
        if original_affinity is not None:
            try:
                parent.cpu_affinity(original_affinity)
            except Exception as error:
                cleanup_errors.append(f"source affinity restore: {error}")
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
    metadata["source_tree_unchanged"] = snapshot == _source_snapshot()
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
        and all(item["returncode"] == 0 for item in metadata["worker_exits"])
    )
    write_json(output_dir / "experiment.json", combined)
    return combined
