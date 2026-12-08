"""Owned spawn placement for the existing sampler; no second lag implementation."""

import json
import math
import multiprocessing
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from ctr_platform.artifacts import canonical_json, file_sha256

RESOURCE_MONITOR_MODES = ("thread", "process")
MAX_STATUS_BYTES = 65_536


class FatalResourceObserverCleanupError(BaseException):
    """An owned observer cannot be reaped; the study/source process must stop."""


def validate_resource_monitor_mode(value: str) -> str:
    if not isinstance(value, str) or value not in RESOURCE_MONITOR_MODES:
        raise ValueError("resource_monitor_mode must be thread or process")
    return value


def _copy_cpu_mask(mask, label):
    if mask is not None and (
        not isinstance(mask, (list, tuple))
        or not mask
        or len(mask) > 4096
        or any(type(n) is not int or not 0 <= n <= 65535 for n in mask)
        or len(set(mask)) != len(mask)
    ):
        raise ValueError(f"{label} requires distinct bounded CPU IDs")
    return list(mask) if mask is not None else None


def _copy_worker_masks(masks, worker_count):
    if masks is None:
        return None
    if not isinstance(masks, (list, tuple)) or len(masks) != worker_count:
        raise ValueError("expected_worker_masks must match the verified workers")
    if any(mask is None for mask in masks):
        raise ValueError("expected_worker_masks requires a mask for each worker")
    return [_copy_cpu_mask(mask, "expected_worker_masks") for mask in masks]


@dataclass(frozen=True, slots=True)
class ProcessIdentity:
    pid: int
    created_at: float

    def __post_init__(self):
        if type(self.pid) is not int or self.pid <= 0:
            raise ValueError("process identity PID must be a positive integer")
        if (
            type(self.created_at) not in (int, float)
            or not math.isfinite(self.created_at)
            or self.created_at <= 0
        ):
            raise ValueError("process identity creation time must be positive and finite")

    @classmethod
    def from_process(cls, process):
        return cls(process.pid, process.create_time())


def _lookup_process(pid):
    import psutil

    return psutil.Process(pid)


def _verified_process(identity):
    process = _lookup_process(identity.pid)
    if not process.is_running() or process.create_time() != identity.created_at:
        raise RuntimeError(f"process identity changed: {identity.pid}")
    return process


def _source_hashes():
    return {
        name: file_sha256(Path(__file__).with_name(name))
        for name in ("resource_observer.py", "experiment.py")
    }


def _send(connection, message):
    raw = canonical_json(message)
    if len(raw) > MAX_STATUS_BYTES:
        raise ValueError("resource observer status exceeds 64 KiB")
    connection.send_bytes(raw)


def _decode(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate resource observer status key")
            result[key] = value
        return result

    if len(raw) > MAX_STATUS_BYTES:
        raise ValueError("resource observer status exceeds 64 KiB")
    message = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(message, dict):
        raise ValueError("resource observer status must be an object")
    canonical_json(message)  # Reject NaN/infinity, including unused metadata.
    return message


def _make_sampler(*args, **kwargs):
    # experiment imports this module; importing it earlier would create a cycle.
    from ctr_platform.experiment import _ResourceMonitor

    return _ResourceMonitor(*args, **kwargs)


def _error_snapshot(errors):
    return {
        "errors": [str(value)[:512] for value in errors[:32]],
        "error_count": len(errors),
        "errors_omitted": max(0, len(errors) - 32),
    }


def _child_entry(config, stop, connection, sampler_factory=None):
    sampler = None
    ready = False
    own = None
    errors = []
    clean = False
    base = {
        "format_version": 1,
        "pid": os.getpid(),
        "created_at": None,
        "source_hashes": _source_hashes(),
        "affinity": None,
        "sampler_override": sampler_factory is not None,
    }
    try:
        owner = multiprocessing.parent_process()
        if owner is None or owner.pid != config["source"]["pid"]:
            raise RuntimeError("observer is not owned by its declared source process")
        own = _lookup_process(os.getpid())
        base["created_at"] = own.create_time()
        source = _verified_process(ProcessIdentity(**config["source"]))
        workers = [_verified_process(ProcessIdentity(**row)) for row in config["workers"]]
        inherited = own.cpu_affinity()
        base["inherited_affinity"] = inherited
        mask = config["source_mask"]
        if mask is not None:
            if not set(mask) <= set(inherited):
                raise ValueError("observer mask exceeds its inherited source allowance")
            own.cpu_affinity(mask)
        base["affinity"] = own.cpu_affinity()
        if mask is not None and set(base["affinity"]) != set(mask):
            raise RuntimeError("observer did not retain the source mask")
        if base["source_hashes"] != config["source_hashes"]:
            raise RuntimeError("observer/sampler source changed before startup")
        factory = sampler_factory or _make_sampler
        sampler = factory(
            Path(config["path"]),
            config["bootstrap"],
            config["group"],
            config["topic"],
            workers,
            source,
            observer_process=own,
            expected_source_mask=config.get("expected_source_mask"),
            expected_worker_masks=config.get("expected_worker_masks"),
            expected_observer_mask=base["affinity"],
        )
        sampler.start()
        deadline = time.perf_counter() + config["ready_timeout_s"]
        while not stop.is_set() and owner.is_alive():
            if not sampler._thread.is_alive():
                raise RuntimeError("resource sampler failed or stopped before requested shutdown")
            if not ready and sampler.complete_lag_samples > 0:
                _send(
                    connection,
                    {
                        **base,
                        "kind": "ready",
                        "sample_count": sampler.sample_count,
                        "complete_lag_samples": sampler.complete_lag_samples,
                        **_error_snapshot(sampler.errors),
                    },
                )
                ready = True
            if not ready and time.perf_counter() >= deadline:
                raise TimeoutError("resource sampler first complete sample timed out")
            stop.wait(0.05)
        clean = ready and stop.is_set() and owner.is_alive()
        if not owner.is_alive():
            errors.append("observer parent exited")
    except BaseException as error:
        errors.append(f"{type(error).__name__}: {error}")
    finally:
        if sampler is not None:
            try:
                sampler.finish()
            except BaseException as error:
                errors.append(f"sampler finish: {type(error).__name__}: {error}")
            errors.extend(sampler.errors)
        observer = None
        if own is not None:
            try:
                cpu = own.cpu_times()
                observer = {
                    "pid": own.pid,
                    "cpu_seconds": float(cpu.user + cpu.system),
                    "rss_bytes": own.memory_info().rss,
                }
            except Exception as error:
                errors.append(f"observer resource sample: {type(error).__name__}: {error}")
        if _source_hashes() != config["source_hashes"]:
            errors.append("observer/sampler source changed while monitoring")
        final = {
            **base,
            "kind": "final",
            "sample_count": sampler.sample_count if sampler else 0,
            "complete_lag_samples": sampler.complete_lag_samples if sampler else 0,
            **_error_snapshot(errors),
            "stopped_cleanly": clean and not errors,
            "observer": observer,
        }
        try:
            _send(connection, final)
        finally:
            connection.close()
    if not final["stopped_cleanly"]:
        raise SystemExit(1)


class ProcessResourceMonitor:
    """Finite parent control plane; sample rows stay in the existing resource file."""

    def __init__(
        self,
        path,
        bootstrap,
        group,
        topic,
        worker_identities,
        source_identity,
        *,
        source_mask,
        expected_source_mask=None,
        expected_worker_masks=None,
        ready_timeout_s=30,
        finish_timeout_s=8,
        _context=None,
        _sampler_factory=None,
    ):
        if (
            not isinstance(source_identity, ProcessIdentity)
            or not 1 <= len(worker_identities) <= 12
            or any(not isinstance(row, ProcessIdentity) for row in worker_identities)
        ):
            raise ValueError("verified source/worker process identities required")
        ids = [source_identity.pid, *(row.pid for row in worker_identities)]
        if len(set(ids)) != len(ids):
            raise ValueError("resource process identities must be distinct")
        source_mask = _copy_cpu_mask(source_mask, "source_mask")
        expected_source_mask = _copy_cpu_mask(expected_source_mask, "expected_source_mask")
        expected_worker_masks = _copy_worker_masks(expected_worker_masks, len(worker_identities))
        for value in (ready_timeout_s, finish_timeout_s):
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 60:
                raise ValueError("observer timeouts must be finite within (0,60]")
        self.path = Path(path)
        self.errors = []
        self.sample_count = self.complete_lag_samples = 0
        self.observer_identity = None
        self._config = {
            "path": str(self.path),
            "bootstrap": bootstrap,
            "group": group,
            "topic": topic,
            "workers": [asdict(row) for row in worker_identities],
            "source": asdict(source_identity),
            "source_mask": list(source_mask) if source_mask is not None else None,
            "expected_source_mask": expected_source_mask,
            "expected_worker_masks": expected_worker_masks,
            "ready_timeout_s": ready_timeout_s,
            "source_hashes": _source_hashes(),
        }
        self._context = _context or multiprocessing.get_context("spawn")
        self._ready_timeout, self._finish_timeout = ready_timeout_s, finish_timeout_s
        self._factory = _sampler_factory
        self._process = self._receiver = self._sender = self._stop = None
        self._attempted = self._closed = False
        self.metadata = {
            "mode": "process",
            "source_identity": asdict(source_identity),
            "worker_identities": self._config["workers"],
            "requested_mask": self._config["source_mask"],
            "expected_source_hashes": self._config["source_hashes"],
            "ready": None,
            "final": None,
            "exitcode": None,
            "forced_termination": False,
            "sampler_override": _sampler_factory is not None,
            "pid": None,
            "created_at": None,
            "affinity": None,
            "inherited_affinity": None,
            "owned_spawn_pid": None,
            "cost_scope": "Separate observer process CPU/RSS is recorded in sampler rows/final status; shares the source allowance, no added CPU budget. Startup inherited mask is observed, not proof all prior imports were pinned.",
        }

    def _message(self, timeout):
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            if self._receiver.poll(min(0.05, max(0, deadline - time.perf_counter()))):
                return _decode(self._receiver.recv_bytes(MAX_STATUS_BYTES))
            if not self._process.is_alive():
                raise RuntimeError("resource observer exited before its status")
        raise TimeoutError("resource observer status timed out")

    def _validate(self, message, kind):
        if (
            type(message.get("format_version")) is not int
            or message["format_version"] != 1
            or message.get("kind") != kind
        ):
            raise ValueError(f"resource observer expected {kind} status")
        identity = ProcessIdentity(message.get("pid"), message.get("created_at"))
        if identity.pid != self._process.pid:
            raise RuntimeError("resource observer actual PID differs from its status")
        process = None
        if kind == "ready":
            process = _verified_process(identity)
        elif self.observer_identity is None or identity != self.observer_identity:
            raise RuntimeError("resource observer identity changed")
        if message.get("source_hashes") != self._config["source_hashes"]:
            raise RuntimeError("resource observer source hashes differ")
        if message.get("sampler_override", False) is not self.metadata["sampler_override"]:
            raise ValueError("resource observer sampler identity differs")
        mask = message.get("affinity")
        if (
            not isinstance(mask, list)
            or any(type(n) is not int or n < 0 for n in mask)
            or len(set(mask)) != len(mask)
        ):
            raise ValueError("observer affinity status is invalid")
        if self._config["source_mask"] is not None and set(mask) != set(
            self._config["source_mask"]
        ):
            raise RuntimeError("resource observer differs from the source CPU mask")
        inherited = message.get("inherited_affinity")
        if (
            not isinstance(inherited, list)
            or not inherited
            or any(type(n) is not int or n < 0 for n in inherited)
            or len(set(inherited)) != len(inherited)
            or not set(mask) <= set(inherited)
        ):
            raise ValueError("resource observer inherited affinity evidence is invalid")
        if process is not None and set(process.cpu_affinity()) != set(mask):
            raise RuntimeError("resource observer actual affinity differs from its status")
        for key in ("sample_count", "complete_lag_samples"):
            if type(message.get(key)) is not int or message[key] < 1:
                raise ValueError("resource observer lacks complete sample evidence")
        if message["complete_lag_samples"] > message["sample_count"]:
            raise ValueError("invalid resource observer sample counters")
        if (
            message["sample_count"] < self.sample_count
            or message["complete_lag_samples"] < self.complete_lag_samples
        ):
            raise ValueError("resource observer counters moved backwards")
        errors = message.get("errors")
        if (
            not isinstance(errors, list)
            or len(errors) > 32
            or any(not isinstance(value, str) or len(value) > 512 for value in errors)
        ):
            raise ValueError("resource observer error status is malformed")
        for key in ("error_count", "errors_omitted"):
            if type(message.get(key)) is not int or message[key] < 0:
                raise ValueError("resource observer error counters must be nonnegative integers")
        if message["error_count"] != len(errors) + message["errors_omitted"]:
            raise ValueError("resource observer error omission accounting differs")
        self.observer_identity = identity
        if kind == "ready":
            self.metadata.update(
                pid=identity.pid,
                created_at=identity.created_at,
                affinity=list(mask),
                inherited_affinity=list(inherited),
            )

    def start(self):
        if self._attempted:
            raise RuntimeError("resource observer startup already attempted")
        self._attempted = True
        try:
            if self.path.exists():
                raise FileExistsError("resource trace already exists")
            self._stop = self._context.Event()
            self._receiver, self._sender = self._context.Pipe(duplex=False)
            self._process = self._context.Process(
                target=_child_entry,
                args=(self._config, self._stop, self._sender, self._factory),
                daemon=True,
                name="resource-observer",
            )
            started = time.perf_counter_ns()
            self._process.start()
            self.metadata["owned_spawn_pid"] = self._process.pid
            self._sender.close()
            ready = self._message(self._ready_timeout)
            self.metadata["ready"] = ready
            self._validate(ready, "ready")
            self.errors[:] = ready["errors"]
            if not self._process.is_alive():
                raise RuntimeError("resource observer died after readiness")
            self.sample_count, self.complete_lag_samples = (
                ready["sample_count"],
                ready["complete_lag_samples"],
            )
            self.metadata["startup_duration_ns"] = time.perf_counter_ns() - started
        except BaseException as error:
            if self._process is not None:
                self.metadata["owned_spawn_pid"] = self._process.pid
            self.errors.append(f"observer startup: {type(error).__name__}: {error}")
            self._cleanup(primary=error)
            raise

    def finish(self):
        if self._closed:
            return
        if self._process is None:
            raise RuntimeError("resource observer was not started")
        primary = None
        deadline = time.perf_counter() + self._finish_timeout
        try:
            self._stop.set()
            final = self._message(self._finish_timeout)  # Receive BEFORE join.
            self.metadata["final"] = final
            self._validate(final, "final")
            self.sample_count, self.complete_lag_samples = (
                final["sample_count"],
                final["complete_lag_samples"],
            )
            errors = final["errors"]
            self.errors[:] = errors  # Final is cumulative, not additional to ready.
            if (
                final.get("stopped_cleanly") is not True
                or final.get("error_count") != 0
                or final.get("errors_omitted") != 0
                or errors
            ):
                raise RuntimeError("resource observer terminal sampling failed")
            observer = final.get("observer")
            if not isinstance(observer, dict) or observer.get("pid") != self.observer_identity.pid:
                raise ValueError("resource observer cost identity is missing")
            if (
                type(observer.get("rss_bytes")) is not int
                or observer["rss_bytes"] < 0
                or type(observer.get("cpu_seconds")) not in (int, float)
                or not math.isfinite(observer["cpu_seconds"])
                or observer["cpu_seconds"] < 0
            ):
                raise ValueError("resource observer cost is invalid")
            self._process.join(max(0, deadline - time.perf_counter()))
            if self._process.is_alive() or self._process.exitcode != 0:
                raise RuntimeError("resource observer did not exit cleanly")
        except BaseException as error:
            primary = error
            self.errors.append(f"observer finish: {type(error).__name__}: {error}")
            raise
        finally:
            self._cleanup(primary=primary, grace_timeout=max(0, deadline - time.perf_counter()))

    def _cleanup(self, *, primary=None, grace_timeout=None):
        if self._closed:
            return
        failures = []

        def attempt(label, operation):
            try:
                return operation()
            except BaseException as error:
                failures.append(f"{label}: {type(error).__name__}: {error}")
                return None

        def alive():
            try:
                return self._process.is_alive()
            except BaseException as error:
                failures.append(f"observer liveness: {type(error).__name__}: {error}")
                return True

        if self._stop is not None:
            attempt("observer stop event", self._stop.set)
        unreaped = False
        if self._process is not None:
            if alive():
                attempt(
                    "observer grace join",
                    lambda: self._process.join(
                        self._finish_timeout if grace_timeout is None else grace_timeout
                    ),
                )
            if alive():
                self.metadata["forced_termination"] = True
                attempt("observer terminate", self._process.terminate)
                attempt("observer terminate join", lambda: self._process.join(3))
            if alive():
                attempt("observer kill", self._process.kill)
                attempt("observer kill join", lambda: self._process.join(3))
            self.metadata["exitcode"] = attempt(
                "observer exit code", lambda: self._process.exitcode
            )
            unreaped = alive()
            if unreaped:
                failures.append("owned resource observer could not be stopped")
            elif hasattr(self._process, "close"):
                attempt("observer process close", self._process.close)
        for connection in (self._receiver, self._sender):
            if connection is not None:
                attempt("observer connection close", connection.close)
        self._closed = True
        self.metadata["unreaped"] = unreaped
        self.metadata["cleanup_errors"] = list(failures)
        self.errors.extend(failures)
        if primary is not None and failures:
            try:
                primary.add_note("resource observer cleanup: " + "; ".join(failures))
            except BaseException:
                pass
        if unreaped:
            if primary is not None and not isinstance(primary, Exception):
                return  # The same original fatal/interrupt already stops the study.
            raise FatalResourceObserverCleanupError(
                "owned observer could not be reaped; source/study must stop"
            ) from primary
        if primary is None and failures:
            raise RuntimeError("resource observer cleanup failed: " + "; ".join(failures))
