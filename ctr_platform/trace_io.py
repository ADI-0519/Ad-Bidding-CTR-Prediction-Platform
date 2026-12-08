"""Role-owned audit capture with bounded probes and untimed spool merging."""

import heapq
import sys
import threading
import time
from collections import deque
from math import isfinite
from pathlib import Path

from ctr_platform.artifacts import canonical_json, write_json

AUDIT_WRITER_MODES = ("shared", "split", "queued")


class FatalAuditCleanupError(BaseException):
    """An unjoinable I/O actor requires exiting the source harness process."""


def validate_writer_mode(value: str) -> str:
    if not isinstance(value, str) or value not in AUDIT_WRITER_MODES:
        raise ValueError("audit_writer_mode must be shared, split or queued")
    return value


def validate_audit_buffer_bytes(value: int) -> int:
    if type(value) is not int or not 4096 <= value <= 1_048_576:
        raise ValueError("audit_buffer_bytes must be an integer within [4096,1048576]")
    return value


def _serialize_record(kind: str, payload: dict) -> bytes:
    if not isinstance(kind, str) or not kind or not isinstance(payload, dict) or "kind" in payload:
        raise ValueError("audit kind and an untagged payload object are required")
    return canonical_json({"kind": kind, **payload}) + b"\n"


def merge_audit_spools(source: Path, collector: Path, output: Path) -> int:
    """Concatenate closed role streams without overwriting existing evidence.

    File order is source/ACK then collector, not execution chronology. Original
    record timestamps remain authoritative. Copying is outside timed capture.
    """
    source, collector, output = Path(source), Path(collector), Path(output)
    if len({path.resolve() for path in (source, collector, output)}) != 3:
        raise ValueError("audit inputs and output must be distinct paths")
    copied = 0
    with output.open("xb") as destination:
        for path in (source, collector):
            with path.open("rb") as stream:
                while chunk := stream.read(1_048_576):
                    if destination.write(chunk) != len(chunk):
                        raise OSError("short audit merge write")
                    copied += len(chunk)
    return copied


class _Span:
    def __init__(self):
        self.count = self.total_ns = self.max_ns = 0
        self.top = []

    def observe(self, started: int, ended: int, kind: str) -> None:
        elapsed = ended - started
        if elapsed < 0:
            raise ValueError("audit probe clock ran backwards")
        self.count += 1
        self.total_ns += elapsed
        self.max_ns = max(self.max_ns, elapsed)
        item = (elapsed, started, ended, kind)
        if len(self.top) < 8:
            heapq.heappush(self.top, item)
        elif item > self.top[0]:
            heapq.heapreplace(self.top, item)

    def summary(self) -> dict:
        return {
            "count": self.count,
            "total_ns": self.total_ns,
            "max_ns": self.max_ns,
            "top": [
                {"duration_ns": elapsed, "started_ns": start, "ended_ns": end, "kind": kind}
                for elapsed, start, end, kind in sorted(self.top, reverse=True)
            ],
        }


class AuditTrace:
    """One source thread, one collector thread and optional bounded I/O actor."""

    def __init__(
        self,
        directory: Path,
        *,
        mode: str = "shared",
        clock_ns=time.perf_counter_ns,
        max_pending_bytes: int = 8_388_608,
        max_pending_records: int = 8192,
        max_frame_bytes: int = 2_097_152,
        drain_timeout_s: float = 10,
        buffer_bytes: int = 8192,
        defer_finalize: bool = False,
    ):
        self.directory = Path(directory)
        self.mode = validate_writer_mode(mode)
        self.buffer_bytes = validate_audit_buffer_bytes(buffer_bytes)
        if type(defer_finalize) is not bool:
            raise ValueError("defer_finalize must be boolean")
        self._defer_finalize = defer_finalize
        self._sealed = self._finalize_attempted = False
        for name, value, upper in (
            ("max_pending_bytes", max_pending_bytes, 8_388_608),
            ("max_pending_records", max_pending_records, 8192),
            ("max_frame_bytes", max_frame_bytes, 2_097_152),
        ):
            if type(value) is not int or not 1 <= value <= upper:
                raise ValueError(f"{name} must be an integer within [1,{upper}]")
        if max_frame_bytes > max_pending_bytes:
            raise ValueError("maximum frame must fit the pending-byte capacity")
        if (
            isinstance(drain_timeout_s, bool)
            or not isinstance(drain_timeout_s, (int, float))
            or not isfinite(drain_timeout_s)
            or not 0 < drain_timeout_s <= 10
        ):
            raise ValueError("drain timeout must be finite within (0,10]")
        self.clock_ns = clock_ns
        shared_lock = threading.Lock()
        self._locks = {
            role: shared_lock if self.mode == "shared" else threading.Lock()
            for role in ("source", "collector")
        }
        self._metric_locks = {role: threading.Lock() for role in self._locks}
        self._owners, self._streams = {}, {}
        self._opened = self._closed = self._capture_complete = False
        self._enter_attempted = False
        self._errors = []
        self._error_lock = threading.Lock()
        self._roles = {
            role: {
                "records": 0,
                "bytes": 0,
                "spans": {
                    name: _Span()
                    for name in ("lock_wait", "format", "write", "enqueue", "queue_wait")
                },
            }
            for role in self._locks
        }
        self._close_ns = 0
        self._merge = {"bytes_copied": 0, "duration_ns": 0, "order": "not_applicable"}
        self._condition = threading.Condition()
        self._pending = deque()
        self._inflight = None
        self._accepting = False
        self._finish_requested = False
        self._writer_failure = None
        self._writer_thread = None
        self._writer_ready, self._writer_done = threading.Event(), threading.Event()
        self._fatal_timeout = False
        self._writer_timeout_diagnostic = None
        self._drain_ns = 0
        self._drain_timeout_s = drain_timeout_s
        self._limits = {
            "max_pending_bytes": max_pending_bytes,
            "max_pending_records": max_pending_records,
            "max_frame_bytes": max_frame_bytes,
            "drain_timeout_s": drain_timeout_s,
        }
        self._queue = {
            key: 0
            for key in (
                "accepted_records",
                "accepted_bytes",
                "written_records",
                "written_bytes",
                "rejected_records",
                "rejected_bytes",
                "rejected_unserialized_records",
                "pending_records",
                "pending_bytes",
                "peak_pending_records",
                "peak_pending_bytes",
            )
        }

    def _open_streams(self):
        if self.mode == "shared":
            stream = (self.directory / "observations.jsonl").open("xb", buffering=self.buffer_bytes)
            self._streams = {"source": stream, "collector": stream}
        else:
            for role in self._locks:
                self._streams[role] = (self.directory / f"{role}-observations.jsonl").open(
                    "xb", buffering=self.buffer_bytes
                )

    def __enter__(self):
        if self._enter_attempted:
            raise FileExistsError("audit capture entry was already attempted")
        self._enter_attempted = True
        self.directory.mkdir(parents=True, exist_ok=True)
        names = ["observations.jsonl", "audit_io.json", "audit_seal.json"]
        if self.mode != "shared":
            names += ["source-observations.jsonl", "collector-observations.jsonl"]
        if self._opened or any((self.directory / name).exists() for name in names):
            raise FileExistsError("audit destination already exists or capture is already open")
        if self.mode == "queued":
            self._writer_thread = threading.Thread(
                target=self._run_writer, name="bounded-audit-writer", daemon=True
            )
            self._writer_thread.start()
            if not self._writer_ready.wait(timeout=10):
                self._fatal_timeout = True
                with self._condition:
                    self._finish_requested = True
                    self._condition.notify_all()
                self._record_error(
                    "writer startup", RuntimeError("writer did not open within 10 seconds")
                )
                fatal = FatalAuditCleanupError(
                    "audit writer startup did not complete; source process must exit"
                )
                self._snapshot_writer_timeout("startup")
                self._publish_metadata(preserve_exception=True, primary=fatal)
                raise fatal
            if self._writer_failure is not None:
                self._writer_thread.join(timeout=self._drain_timeout_s)
                if self._writer_thread.is_alive():
                    self._fatal_timeout = True
                    fatal = FatalAuditCleanupError(
                        "failed audit writer cannot be joined; source process must exit"
                    )
                    self._snapshot_writer_timeout("startup_join")
                    self._publish_metadata(preserve_exception=True, primary=fatal)
                    raise fatal
                self._publish_metadata(preserve_exception=True)
                raise RuntimeError(f"audit writer startup failed: {self._writer_failure}")
            with self._condition:
                self._accepting = True
        else:
            try:
                self._open_streams()
            except BaseException:
                self._close_streams()
                raise
        self._opened = True
        return self

    def _record_error(self, stage, error):
        with self._error_lock:
            if len(self._errors) < 32:
                self._errors.append(f"{stage}: {type(error).__name__}: {error}")

    def _observe(self, role, stage, start, end, kind):
        with self._metric_locks[role]:
            self._roles[role]["spans"][stage].observe(start, end, kind)

    def _persist(self, role, kind, encoded):
        started = self.clock_ns()
        written = self._streams[role].write(encoded)
        ended = self.clock_ns()
        if written != len(encoded):
            raise OSError("short buffered audit write")
        with self._metric_locks[role]:
            values = self._roles[role]
            values["records"] += 1
            values["bytes"] += written
            values["spans"]["write"].observe(started, ended, kind)

    def _enqueue(self, role, kind, encoded):
        with self._condition:
            size = len(encoded)
            reason = None
            if not self._accepting or self._writer_failure is not None:
                reason = "audit queue is not accepting after a sticky error"
            elif size > self._limits["max_frame_bytes"]:
                reason = "audit frame exceeds its byte capacity"
            elif (
                self._queue["pending_records"] + 1 > self._limits["max_pending_records"]
                or self._queue["pending_bytes"] + size > self._limits["max_pending_bytes"]
            ):
                reason = "audit queue capacity exhausted"
            if reason is not None:
                self._queue["rejected_records"] += 1
                self._queue["rejected_bytes"] += size
                self._accepting = False
                raise RuntimeError(reason)
            self._pending.append((role, kind, encoded, self.clock_ns()))
            self._queue["accepted_records"] += 1
            self._queue["accepted_bytes"] += size
            self._queue["pending_records"] += 1
            self._queue["pending_bytes"] += size
            for suffix in ("records", "bytes"):
                self._queue[f"peak_pending_{suffix}"] = max(
                    self._queue[f"peak_pending_{suffix}"], self._queue[f"pending_{suffix}"]
                )
            self._condition.notify()

    def _run_writer(self):
        try:
            self._open_streams()
            self._writer_ready.set()
            while True:
                with self._condition:
                    while not self._pending and not self._finish_requested:
                        self._condition.wait()
                    if not self._pending:
                        break
                    self._inflight = self._pending.popleft()
                    role, kind, encoded, queued_at = self._inflight
                # Never hold the queue condition while performing file I/O.
                self._observe(role, "queue_wait", queued_at, self.clock_ns(), kind)
                self._persist(role, kind, encoded)
                size = len(encoded)
                with self._condition:
                    self._inflight = None
                    del encoded
                    self._queue["written_records"] += 1
                    self._queue["written_bytes"] += size
                    self._queue["pending_records"] -= 1
                    self._queue["pending_bytes"] -= size
                    self._condition.notify_all()
        except BaseException as error:
            self._writer_failure = error
            self._record_error("writer", error)
            with self._condition:
                self._accepting = False
                self._finish_requested = True
                self._condition.notify_all()
        finally:
            self._close_streams()
            self._writer_ready.set()
            self._writer_done.set()

    def write(self, role, kind, payload):
        try:
            if not self._opened or self._closed or role not in self._streams:
                raise RuntimeError("audit capture is not open for this role")
            if self.mode == "queued":
                with self._condition:
                    if not self._accepting or self._writer_failure is not None:
                        self._queue["rejected_records"] += 1
                        self._queue["rejected_unserialized_records"] += 1
                        raise RuntimeError("audit queue stopped after a sticky error")
            wait_started = self.clock_ns()
            with self._locks[role]:
                acquired = self.clock_ns()
                owner = threading.get_ident()
                if role in self._owners and self._owners[role] != owner:
                    raise RuntimeError("an audit role cannot be shared by multiple writing threads")
                self._owners[role] = owner
                format_started = self.clock_ns()
                encoded = _serialize_record(kind, payload)
                formatted = self.clock_ns()
                if self.mode == "queued":
                    self._enqueue(role, kind, encoded)
                else:
                    self._persist(role, kind, encoded)
                ended = self.clock_ns()
            self._observe(role, "lock_wait", wait_started, acquired, kind)
            self._observe(role, "format", format_started, formatted, kind)
            if self.mode == "queued":
                self._observe(role, "enqueue", formatted, ended, kind)
        except BaseException as error:
            self._record_error(f"{role} capture", error)
            if self.mode == "queued":
                with self._condition:
                    self._accepting = False
            raise

    def _close_streams(self):
        started = self.clock_ns()
        seen = set()
        for stream in self._streams.values():
            if id(stream) in seen:
                continue
            seen.add(id(stream))
            try:
                stream.close()
            except BaseException as error:
                self._record_error("close", error)
        self._close_ns = max(0, self.clock_ns() - started)

    def summary(self):
        roles = {}
        for role, values in self._roles.items():
            with self._metric_locks[role]:
                roles[role] = {
                    "records": values["records"],
                    "bytes": values["bytes"],
                    "spans": {name: span.summary() for name, span in values["spans"].items()},
                }
        report = {
            "mode": self.mode,
            "per_stream_buffer_bytes": self.buffer_bytes,
            "number_streams": 1 if self.mode == "shared" else 2,
            "maximum_total_buffer_bytes": self.buffer_bytes * (1 if self.mode == "shared" else 2),
            "buffer_memory_scope": "configured binary I/O buffer capacity, additional to queue payload limits, foreground encoding temporaries and bounded container overhead; not fsync durability",
            "capture_complete": self._capture_complete,
            "capture_sealed": self._sealed,
            "errors": list(self._errors),
            "roles": roles,
            "close_duration_ns": self._close_ns,
            "merge": dict(self._merge),
            "scope": "whole capture including warm-up/measurement/drain; local wall spans include scheduling/GIL and buffered I/O, exclude role/probe bookkeeping; not CPU time or fsync latency",
            "intervention": "same serializer; shared role lock/file, split owned role files, or bounded queued writes to those same role files",
        }
        if self.mode == "queued":
            with self._condition:
                queue = dict(self._queue)
                oldest = self._inflight[3] if self._inflight is not None else None
                if self._pending:
                    oldest = (
                        self._pending[0][3] if oldest is None else min(oldest, self._pending[0][3])
                    )
                queue.update(
                    {
                        "limits": dict(self._limits),
                        "pending_oldest_age_ns": max(0, self.clock_ns() - oldest)
                        if oldest is not None
                        else 0,
                        "accepting": self._accepting,
                        "writer_alive": self._writer_thread is not None
                        and self._writer_thread.is_alive(),
                        "fatal_cleanup_timeout": self._fatal_timeout,
                        "drain_duration_ns": self._drain_ns,
                        "memory_scope": "serialized accepted frames including in-flight; foreground encoding temporaries and bounded container overhead are additional",
                    }
                )
            report["queue"] = queue
        if self._writer_timeout_diagnostic is not None:
            report["writer_timeout_diagnostic"] = {
                **self._writer_timeout_diagnostic,
                "frames": [dict(frame) for frame in self._writer_timeout_diagnostic["frames"]],
            }
        return report

    def _snapshot_writer_timeout(self, phase):
        """Fault-time observation only; never retain frames or affect fatal cleanup."""
        diagnostic = {
            "phase": phase,
            "status": "unavailable",
            "observed_monotonic_ns": None,
            "writer_ident": None,
            "writer_native_id": None,
            "frames": [],
            "truncated": False,
            "scope": "best-effort non-atomic Python stack of the owned writer at fatal timeout; innermost first; no locals/source/native stack or deadlock proof; not acceptance evidence",
        }
        frame = None
        try:
            diagnostic["observed_monotonic_ns"] = self.clock_ns()
            diagnostic["writer_ident"] = self._writer_thread.ident
            diagnostic["writer_native_id"] = self._writer_thread.native_id
            frame = sys._current_frames().get(diagnostic["writer_ident"])
            if frame is None:
                diagnostic["status"] = "missing"
            else:
                while frame is not None and len(diagnostic["frames"]) < 16:
                    diagnostic["frames"].append(
                        {
                            "filename": frame.f_code.co_filename[:1024],
                            "function": frame.f_code.co_name[:256],
                            "lineno": frame.f_lineno,
                        }
                    )
                    frame = frame.f_back
                diagnostic["truncated"] = frame is not None
                diagnostic["status"] = "captured"
        except BaseException as error:
            # A fatal timeout is already established: even diagnostic interrupts
            # must not replace it or expose arbitrary exception messages.
            diagnostic.update(
                status="unavailable",
                frames=[],
                truncated=False,
                error_type=type(error).__name__[:128],
            )
        finally:
            frame = None
        self._writer_timeout_diagnostic = diagnostic

    def _publish_metadata(self, *, preserve_exception, name="audit_io.json", primary=None):
        try:
            write_json(self.directory / name, self.summary())
        except BaseException as error:
            self._record_error("audit metadata", error)
            self._capture_complete = False
            if not isinstance(error, Exception):
                if primary is not None and not isinstance(primary, Exception):
                    primary.add_note(f"audit metadata also failed: {type(error).__name__}: {error}")
                    return
                raise error from primary
            if not preserve_exception:
                raise

    def seal(self, *, exception=None):
        """Close bounded capture actors without merging or claiming completeness."""
        if self._closed:
            return
        self._closed = True
        if exception is not None:
            self._record_error("application capture", exception)
        if self.mode == "queued":
            started = self.clock_ns()
            with self._condition:
                self._accepting = False
                self._finish_requested = True
                self._condition.notify_all()
            self._writer_thread.join(timeout=self._drain_timeout_s)
            self._drain_ns = max(0, self.clock_ns() - started)
            if self._writer_thread.is_alive():
                self._fatal_timeout = True
                self._record_error(
                    "writer drain", RuntimeError("writer did not stop within drain budget")
                )
                fatal = (
                    exception
                    if exception is not None and not isinstance(exception, Exception)
                    else FatalAuditCleanupError(
                        "audit writer cannot be joined; source process must exit"
                    )
                )
                self._snapshot_writer_timeout("drain")
                self._publish_metadata(preserve_exception=True, primary=fatal)
                if exception is not None and not isinstance(exception, Exception):
                    exception.add_note(
                        "audit writer also could not be joined within its drain budget"
                    )
                    return  # The original fatal/interrupt still aborts the source/study.
                raise fatal
            if (
                self._queue["pending_records"]
                or self._queue["pending_bytes"]
                or self._queue["accepted_records"] != self._queue["written_records"]
                or self._queue["accepted_bytes"] != self._queue["written_bytes"]
                or self._queue["rejected_records"]
            ):
                self._record_error(
                    "queue conservation", RuntimeError("audit frames were rejected or not written")
                )
        else:
            self._close_streams()
        self._sealed = True
        self._publish_metadata(
            preserve_exception=exception is not None,
            name="audit_io.json" if self._errors else "audit_seal.json",
            primary=exception,
        )
        if exception is None and self._errors:
            raise RuntimeError(f"audit capture incomplete: {self._errors[0]}")

    def finalize(self):
        """Merge only closed healthy streams; retain exclusive output creation."""
        if self._capture_complete:
            return
        if not self._sealed or self._errors or self._finalize_attempted:
            raise RuntimeError("audit finalization requires healthy sealed capture")
        self._finalize_attempted = True
        primary = None
        if not self._errors:
            try:
                expected_bytes = sum(values["bytes"] for values in self._roles.values())
                if self.mode != "shared":
                    started = self.clock_ns()
                    copied = merge_audit_spools(
                        self.directory / "source-observations.jsonl",
                        self.directory / "collector-observations.jsonl",
                        self.directory / "observations.jsonl",
                    )
                    if copied != expected_bytes:
                        raise OSError("merged audit size differs from captured record bytes")
                    self._merge.update(
                        {
                            "bytes_copied": copied,
                            "duration_ns": self.clock_ns() - started,
                            "order": "source_then_collector_not_chronological",
                        }
                    )
                elif (self.directory / "observations.jsonl").stat().st_size != expected_bytes:
                    raise OSError("shared audit size differs from captured record bytes")
                self._capture_complete = True
            except BaseException as error:
                self._record_error("finalize capture", error)
                primary = error
        self._publish_metadata(preserve_exception=primary is not None, primary=primary)
        if primary is not None and not isinstance(primary, Exception):
            raise primary
        if self._errors:
            raise RuntimeError(f"audit capture incomplete: {self._errors[0]}") from primary

    def __exit__(self, exception_type, exception, traceback):
        self.seal(exception=exception)
        if exception_type is None and not self._defer_finalize:
            self.finalize()
        return False
