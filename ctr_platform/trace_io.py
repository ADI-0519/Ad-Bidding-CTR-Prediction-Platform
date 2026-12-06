"""Role-owned audit capture with bounded probes and untimed spool merging."""

import heapq
import threading
import time
from pathlib import Path

from ctr_platform.artifacts import canonical_json, write_json

AUDIT_WRITER_MODES = ("shared", "split")


def validate_writer_mode(value: str) -> str:
    if not isinstance(value, str) or value not in AUDIT_WRITER_MODES:
        raise ValueError("audit_writer_mode must be shared or split")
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
    """Exactly one writing thread per role; the lock/file mapping is the treatment."""

    def __init__(self, directory: Path, *, mode: str = "shared", clock_ns=time.perf_counter_ns):
        self.directory = Path(directory)
        self.mode = validate_writer_mode(mode)
        self.clock_ns = clock_ns
        shared_lock = threading.Lock()
        self._locks = {
            role: shared_lock if self.mode == "shared" else threading.Lock()
            for role in ("source", "collector")
        }
        self._owners = {}
        self._streams = {}
        self._opened = self._closed = self._capture_complete = False
        self._errors = []
        self._error_lock = threading.Lock()
        self._roles = {
            role: {
                "records": 0,
                "bytes": 0,
                "spans": {name: _Span() for name in ("lock_wait", "format", "write")},
            }
            for role in ("source", "collector")
        }
        self._close_ns = 0
        self._merge = {"bytes_copied": 0, "duration_ns": 0, "order": "not_applicable"}

    def __enter__(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        names = ["observations.jsonl", "audit_io.json"]
        if self.mode == "split":
            names += ["source-observations.jsonl", "collector-observations.jsonl"]
        if self._opened or any((self.directory / name).exists() for name in names):
            raise FileExistsError("audit destination already exists or capture is already open")
        try:
            if self.mode == "shared":
                stream = (self.directory / "observations.jsonl").open("xb")
                self._streams = {"source": stream, "collector": stream}
            else:
                for role in ("source", "collector"):
                    self._streams[role] = (self.directory / f"{role}-observations.jsonl").open("xb")
        except BaseException:
            for stream in self._streams.values():
                stream.close()
            raise
        self._opened = True
        return self

    def _record_error(self, stage: str, error: BaseException) -> None:
        with self._error_lock:
            if len(self._errors) < 32:
                self._errors.append(f"{stage}: {type(error).__name__}: {error}")

    def write(self, role: str, kind: str, payload: dict) -> None:
        try:
            if not self._opened or self._closed or role not in self._streams:
                raise RuntimeError("audit capture is not open for this role")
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
                written = self._streams[role].write(encoded)
                ended = self.clock_ns()
                if written != len(encoded):
                    raise OSError("short buffered audit write")
            # These per-role statistics have one owner and do not extend the I/O lock.
            values = self._roles[role]
            values["records"] += 1
            values["bytes"] += written
            for name, start, end in (
                ("lock_wait", wait_started, acquired),
                ("format", format_started, formatted),
                ("write", formatted, ended),
            ):
                values["spans"][name].observe(start, end, kind)
        except BaseException as error:
            self._record_error(f"{role} capture", error)
            raise

    def summary(self) -> dict:
        return {
            "mode": self.mode,
            "capture_complete": self._capture_complete,
            "errors": list(self._errors),
            "roles": {
                role: {
                    "records": values["records"],
                    "bytes": values["bytes"],
                    "spans": {name: span.summary() for name, span in values["spans"].items()},
                }
                for role, values in self._roles.items()
            },
            "close_duration_ns": self._close_ns,
            "merge": dict(self._merge),
            "scope": "whole capture including warm-up/measurement/drain; local wall spans include scheduling/GIL and buffered I/O, exclude role/probe bookkeeping; not CPU time or fsync latency",
            "intervention": "shared role lock/file versus distinct role locks/files; same serializer and probes",
        }

    def __exit__(self, exception_type, _exception, _traceback):
        self._closed = True
        if _exception is not None:
            self._record_error("application capture", _exception)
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
        if exception_type is None and not self._errors:
            if self.mode == "split":
                started = self.clock_ns()
                try:
                    copied = merge_audit_spools(
                        self.directory / "source-observations.jsonl",
                        self.directory / "collector-observations.jsonl",
                        self.directory / "observations.jsonl",
                    )
                    if copied != sum(values["bytes"] for values in self._roles.values()):
                        raise OSError("merged audit size differs from captured record bytes")
                    self._merge.update(
                        {
                            "bytes_copied": copied,
                            "duration_ns": self.clock_ns() - started,
                            "order": "source_then_collector_not_chronological",
                        }
                    )
                except BaseException as error:
                    self._record_error("merge", error)
            elif (self.directory / "observations.jsonl").stat().st_size != sum(
                values["bytes"] for values in self._roles.values()
            ):
                self._record_error(
                    "capture size", OSError("shared audit size differs from captured record bytes")
                )
            self._capture_complete = not self._errors
        try:
            write_json(self.directory / "audit_io.json", self.summary())
        except BaseException as error:
            self._record_error("audit metadata", error)
            self._capture_complete = False
            if exception_type is None:
                raise
        if exception_type is None and self._errors:
            raise RuntimeError(f"audit capture incomplete: {self._errors[0]}")
        return False
