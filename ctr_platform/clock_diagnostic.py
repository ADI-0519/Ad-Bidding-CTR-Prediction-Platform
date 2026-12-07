"""Bounded clock evidence, never a clock repair or future-stability certificate."""

import math
import os
import platform
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

from ctr_platform.artifacts import file_sha256, write_json

_SECOND_NS = 1_000_000_000
_MAX_NS = 2**63 - 1


def _integer(value: int, name: str, minimum: int = 0, maximum: int = _MAX_NS) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer within [{minimum},{maximum}]")
    return value


@dataclass(frozen=True, slots=True)
class ClockSample:
    monotonic_before_ns: int
    epoch_first_ns: int
    epoch_last_ns: int
    monotonic_after_ns: int

    def __post_init__(self) -> None:
        for name in self.__dataclass_fields__:
            _integer(getattr(self, name), name)

    @property
    def ordered(self) -> bool:
        return (
            self.monotonic_before_ns <= self.monotonic_after_ns
            and self.epoch_first_ns <= self.epoch_last_ns
        )

    @property
    def offset_interval(self) -> tuple[int, int]:
        return (
            self.epoch_first_ns - self.monotonic_after_ns,
            self.epoch_last_ns - self.monotonic_before_ns,
        )


class ClockEvidence:
    """Keep category counts and the distinct anomalous-sample union separately."""

    def __init__(
        self,
        *,
        max_events: int = 64,
        offset_drop_threshold_ns: int = 100_000,
        resolution_padding_ns: int = 0,
    ):
        self.max_events = _integer(max_events, "max_events", 1, 1024)
        self.threshold = _integer(
            offset_drop_threshold_ns, "offset_drop_threshold_ns", 0, _SECOND_NS
        )
        self.resolution_padding = _integer(resolution_padding_ns, "resolution_padding_ns")
        self.samples = self.negative_epoch = self.negative_mono = self.offset_drops = (
            self.anomalies
        ) = 0
        self.first: ClockSample | None = None
        self.last: ClockSample | None = None
        self.events: list[dict] = []
        self.min_bracket: int | None = None
        self.max_bracket: int | None = None

    def observe(self, sample: ClockSample) -> None:
        if not isinstance(sample, ClockSample):
            raise ValueError("ClockEvidence requires a validated ClockSample")
        previous = self.last
        epoch_reverse = sample.epoch_last_ns < sample.epoch_first_ns or (
            previous is not None and sample.epoch_first_ns < previous.epoch_last_ns
        )
        mono_reverse = sample.monotonic_after_ns < sample.monotonic_before_ns or (
            previous is not None and sample.monotonic_before_ns < previous.monotonic_after_ns
        )
        gap = None
        if previous is not None and previous.ordered and sample.ordered and not mono_reverse:
            gap = (previous.offset_interval[0] - self.resolution_padding) - (
                sample.offset_interval[1] + self.resolution_padding
            )
        dropped = gap is not None and gap > self.threshold
        self.samples += 1
        self.negative_epoch += int(epoch_reverse)
        self.negative_mono += int(mono_reverse)
        self.offset_drops += int(dropped)
        bracket = sample.monotonic_after_ns - sample.monotonic_before_ns
        self.min_bracket = bracket if self.min_bracket is None else min(self.min_bracket, bracket)
        self.max_bracket = bracket if self.max_bracket is None else max(self.max_bracket, bracket)
        if epoch_reverse or mono_reverse or dropped:
            self.anomalies += 1
            if len(self.events) < self.max_events:
                self.events.append(
                    {
                        "sample": self.samples,
                        "current": asdict(sample),
                        "previous": asdict(previous) if previous else None,
                        "epoch_reversed": epoch_reverse,
                        "monotonic_reversed": mono_reverse,
                        "offset_interval_dropped": dropped,
                        "offset_interval_gap_ns": gap,
                    }
                )
        self.first = self.first or sample
        self.last = sample

    def summary(self) -> dict:
        omitted = self.anomalies - len(self.events)
        return {
            "samples": self.samples,
            "negative_epoch_samples": self.negative_epoch,
            "negative_monotonic_samples": self.negative_mono,
            "offset_interval_drop_samples": self.offset_drops,
            "resolution_padding_ns": self.resolution_padding,
            "anomaly_samples": self.anomalies,
            "events_saved": len(self.events),
            "events_omitted": omitted,
            "events_truncated": omitted > 0,
            "events": list(self.events),
            "first_sample": asdict(self.first) if self.first else None,
            "last_sample": asdict(self.last) if self.last else None,
            "minimum_clock_read_bracket_ns": self.min_bracket,
            "maximum_clock_read_bracket_ns": self.max_bracket,
        }


def _optional_text(path: str, *, link: bool = False) -> str | None:
    try:
        if link:
            return os.readlink(path)
        with Path(path).open(encoding="ascii") as stream:
            text = stream.read(4097)
        return text.strip() if len(text) <= 4096 else None
    except (OSError, UnicodeError):
        return None


def _runtime(injected: bool) -> dict:
    try:
        affinity = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
    except OSError:
        affinity = None
    return {
        "python": sys.version,
        "pid": os.getpid(),
        "platform": sys.platform,
        "kernel": platform.release(),
        "machine": platform.machine(),
        "affinity": affinity,
        "injected_clock_readers": injected,
        "interval_clock": "injected" if injected else "perf_counter",
        "builtin_clock_info": {
            name: vars(time.get_clock_info(name)) for name in ("time", "perf_counter", "monotonic")
        },
        "clocksource": _optional_text(
            "/sys/devices/system/clocksource/clocksource0/current_clocksource"
        ),
        "boot_id": _optional_text("/proc/sys/kernel/random/boot_id"),
        "time_namespace": _optional_text("/proc/self/ns/time", link=True),
    }


def _resolution_padding_ns(clock_info: dict) -> int:
    resolutions = [clock_info[name]["resolution"] for name in ("time", "perf_counter")]
    if any(
        type(value) not in (int, float) or not math.isfinite(value) or value <= 0
        for value in resolutions
    ):
        raise ValueError("reported clock resolutions must be positive finite numbers")
    padding = math.ceil(sum(Fraction(str(value)) for value in resolutions) * _SECOND_NS)
    return _integer(padding, "resolution_padding_ns")


def run_clock_diagnostic(
    output: Path,
    *,
    duration_seconds: float = 120,
    sample_rate: int = 500,
    max_samples: int = 100_000,
    max_events: int = 64,
    offset_drop_threshold_ns: int = 100_000,
    epoch_ns: Callable[[], int] = time.time_ns,
    monotonic_ns: Callable[[], int] = time.perf_counter_ns,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Sample one process and exclusively preserve complete or failed evidence.

    Nominal iterations and each wait are bounded even if an injected diagnostic
    clock stops progressing. OS preemption/I/O can still delay any Python call.
    """
    if (
        type(duration_seconds) not in (int, float)
        or not math.isfinite(duration_seconds)
        or not 0 < duration_seconds <= 600
    ):
        raise ValueError("duration_seconds must be finite within (0,600]")
    duration = Fraction(str(duration_seconds)) * _SECOND_NS
    if duration.denominator != 1 or duration < 1:
        raise ValueError("duration requires whole positive nanoseconds")
    duration_ns = int(duration)
    _integer(sample_rate, "sample_rate", 1, 10_000)
    _integer(max_samples, "max_samples", 1, 1_000_000)
    planned = (duration_ns * sample_rate + _SECOND_NS - 1) // _SECOND_NS
    if planned > max_samples:
        raise ValueError("requested duration/rate exceeds max_samples")
    if not all(callable(reader) for reader in (epoch_ns, monotonic_ns, sleep)):
        raise ValueError("clock readers and sleep must be callable")
    output = Path(output)
    if output.exists():
        raise FileExistsError("clock diagnostic output already exists")
    runtime = _runtime(epoch_ns is not time.time_ns or monotonic_ns is not time.perf_counter_ns)
    padding = (
        0
        if runtime["injected_clock_readers"]
        else _resolution_padding_ns(runtime["builtin_clock_info"])
    )
    evidence = ClockEvidence(
        max_events=max_events,
        offset_drop_threshold_ns=offset_drop_threshold_ns,
        resolution_padding_ns=padding,
    )
    source_paths = (Path(__file__), Path(__file__).with_name("artifacts.py"))
    hashes = {path.name: file_sha256(path) for path in source_paths}
    started = finished = None
    error = None
    completed = False
    try:
        started = _integer(monotonic_ns(), "control monotonic start")
        deadline = started + duration_ns
        for index in range(planned):
            if index and _integer(monotonic_ns(), "control monotonic") >= deadline:
                break
            evidence.observe(ClockSample(monotonic_ns(), epoch_ns(), epoch_ns(), monotonic_ns()))
            remaining = min(started + (index + 1) * _SECOND_NS // sample_rate, deadline) - _integer(
                monotonic_ns(), "control monotonic"
            )
            if remaining > 0:
                sleep(min(remaining / _SECOND_NS, 1 / sample_rate))
        finished = _integer(monotonic_ns(), "control monotonic finish")
        completed = finished - started >= duration_ns
    except Exception as failure:
        error = {"type": type(failure).__name__, "message": str(failure)[:1000]}
    result = evidence.summary()
    unchanged = hashes == {path.name: file_sha256(path) for path in source_paths}
    if not unchanged and error is None:
        error = {
            "type": "SourceChanged",
            "message": "diagnostic/writer source changed while sampling",
        }
    status = (
        "anomalies_observed"
        if result["anomaly_samples"]
        else "failed"
        if error
        else "no_anomalies_observed"
        if completed
        else "incomplete"
    )
    result.update(
        {
            "format_version": 1,
            "status": status,
            "completed": completed and error is None,
            "clock_stability_certified": False,
            "error": error,
            "configuration": {
                "duration_seconds": duration_seconds,
                "duration_ns": duration_ns,
                "sample_rate": sample_rate,
                "planned_samples": planned,
                "max_samples": max_samples,
                "max_events": max_events,
                "offset_drop_threshold_ns": offset_drop_threshold_ns,
                "resolution_padding_ns": padding,
            },
            "timing": {
                "started_monotonic_ns": started,
                "finished_monotonic_ns": finished,
                "observed_duration_ns": finished - started
                if started is not None and finished is not None
                else None,
                "stop_reason": "reader_or_sleep_failed"
                if error
                else "duration_elapsed"
                if completed
                else "planned_samples_exhausted_before_duration",
            },
            "runtime": runtime,
            "source_hashes": hashes,
            "source_unchanged": unchanged,
            "scope": "One-process sampled clock evidence, not synchronization/authenticity or future stability certification; numeric epoch integers require exact parsing; offset gap is bracket-separated evidence, not a calibrated adjustment magnitude; no host/CPU/worker/deadline/pacer settings changed",
        }
    )
    write_json(output, result)
    return result
