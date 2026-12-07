"""Bounded matched caller-thread CPU/wall evidence around real capture calls."""

import heapq
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

from ctr_platform.telemetry import _ns

_T = TypeVar("_T")


@dataclass(slots=True)
class _Role:
    native_thread_id: int | None = None
    attempted_calls: int = 0
    body_calls: int = 0
    timed_calls: int = 0
    failed_calls: int = 0
    timing_errors: int = 0
    wall_total_ns: int = 0
    cpu_total_ns: int = 0
    cpu_exceeds_wall_calls: int = 0
    top: list[tuple[int, int, dict]] = field(default_factory=list)


class CaptureAttribution:
    """One owned writer per role; snapshots are read after paced threads join."""

    def __init__(
        self,
        *,
        wall_ns: Callable[[], int] = time.perf_counter_ns,
        cpu_ns: Callable[[], int] = time.thread_time_ns,
        native_id: Callable[[], int] = threading.get_native_id,
    ):
        if not all(callable(reader) for reader in (wall_ns, cpu_ns, native_id)):
            raise ValueError("capture attribution readers must be callable")
        self.wall_ns, self.cpu_ns, self.native_id = wall_ns, cpu_ns, native_id
        self._roles = {name: _Role() for name in ("source", "collector")}
        self._errors: list[str] = []
        self._error_count = 0
        self._error_lock = threading.Lock()
        self._clock_info = {
            name: vars(time.get_clock_info(name)) for name in ("perf_counter", "thread_time")
        }

    def _error(self, role: str, error: BaseException) -> None:
        try:
            description = str(error)[:1000]
        except BaseException:
            description = "<diagnostic message unavailable>"
        message = f"{role}: {type(error).__name__}: {description}"
        with self._error_lock:
            self._error_count += 1
            if role in self._roles:
                self._roles[role].timing_errors += 1
            if len(self._errors) < 32:
                self._errors.append(message)

    def call(self, role: str, kind: str, operation: Callable[[], _T]) -> _T:
        if role not in self._roles or not isinstance(kind, str) or not 1 <= len(kind) <= 80:
            error = ValueError("known role and bounded nonempty capture kind required")
            self._error(str(role)[:80], error)
            raise error
        state = self._roles[role]
        state.attempted_calls += 1
        try:
            tid = _ns(self.native_id(), "native thread ID")
            if tid == 0 or state.native_thread_id not in (None, tid):
                raise ValueError("capture role native thread changed or is invalid")
            state.native_thread_id = tid
            started = _ns(self.wall_ns(), "capture wall start")
            cpu_started = _ns(self.cpu_ns(), "capture CPU start")
        except BaseException as error:
            self._error(role, error)
            raise
        primary = None
        state.body_calls += 1
        try:
            return operation()
        except BaseException as error:
            primary = error
            state.failed_calls += 1
            raise
        finally:
            try:
                cpu_finished = _ns(self.cpu_ns(), "capture CPU finish")
                finished = _ns(self.wall_ns(), "capture wall finish")
                if cpu_finished < cpu_started or finished < started:
                    raise ValueError("capture attribution clock went backwards")
                wall, cpu = finished - started, cpu_finished - cpu_started
                row = {
                    "kind": kind,
                    "native_thread_id": tid,
                    "started_ns": started,
                    "finished_ns": finished,
                    "cpu_started_ns": cpu_started,
                    "cpu_finished_ns": cpu_finished,
                    "wall_ns": wall,
                    "cpu_ns": cpu,
                    "body_succeeded": primary is None,
                    "body_error_type": type(primary).__name__ if primary is not None else None,
                }
                state.timed_calls += 1
                state.wall_total_ns += wall
                state.cpu_total_ns += cpu
                state.cpu_exceeds_wall_calls += int(cpu > wall)
                item = (wall, state.attempted_calls, row)
                if len(state.top) < 8:
                    heapq.heappush(state.top, item)
                elif item > state.top[0]:
                    heapq.heapreplace(state.top, item)
            except BaseException as diagnostic_error:
                self._error(role, diagnostic_error)
                if primary is None:
                    raise
                try:
                    primary.add_note(
                        f"capture attribution failed: {type(diagnostic_error).__name__}: {str(diagnostic_error)[:1000]}"
                    )
                except BaseException:
                    # Diagnostic decoration cannot replace the original failure.
                    pass

    def summary(self) -> dict:
        roles = {}
        for name, state in self._roles.items():
            top = [row for _, _, row in sorted(state.top, reverse=True)]
            roles[name] = {
                "native_thread_id": state.native_thread_id,
                **{
                    key: getattr(state, key)
                    for key in (
                        "attempted_calls",
                        "body_calls",
                        "timed_calls",
                        "failed_calls",
                        "timing_errors",
                        "wall_total_ns",
                        "cpu_total_ns",
                        "cpu_exceeds_wall_calls",
                    )
                },
                "top_calls": top,
                "top_saved": len(top),
                "top_omitted": state.timed_calls - len(top),
                "top_truncated": state.timed_calls > len(top),
            }
        return {
            "enabled": True,
            "valid": self._error_count == 0,
            "pid": os.getpid(),
            "roles": roles,
            "errors": list(self._errors),
            "error_count": self._error_count,
            "errors_omitted": self._error_count - len(self._errors),
            "builtin_clock_info": self._clock_info,
            "injected_timers": self.wall_ns is not time.perf_counter_ns
            or self.cpu_ns is not time.thread_time_ns,
            "clock_readers": {"wall": "time.perf_counter_ns", "cpu": "time.thread_time_ns"},
            "scope": "Opt-in instrumented diagnostic, never rate/capacity evidence. Matched whole super.write call in its caller thread, including existing lock/format/write/bookkeeping and nonsimultaneous timer acquisition; not stage CPU, disk latency or GIL/ready-state attribution. Queued calls measure admission, not persistence; actor lifecycle CPU is separate. CPU>wall is retained without clamping; units are not calibrated accounting accuracy. Timed failed bodies remain samples, never imputed admissions; top eight by wall per owned role.",
        }
