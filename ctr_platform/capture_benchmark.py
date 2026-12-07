"""Real-file audit component workload; no Kafka, models or serving-capacity claim."""

import gc
import profile as python_profile
import threading
import time
from array import array
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

import psutil

from ctr_platform.arrival import summarize_arrivals
from ctr_platform.artifacts import canonical_json, write_json
from ctr_platform.benchmark import (
    GCPauseTrace,
    _snapshot_reproducibility,
    _wait_until,
    validate_limits,
)
from ctr_platform.capture_attribution import CaptureAttribution
from ctr_platform.experiment import _runtime, _source_snapshot
from ctr_platform.sampling import _json
from ctr_platform.trace_io import (
    AuditTrace,
    FatalAuditCleanupError,
    validate_audit_buffer_bytes,
    validate_writer_mode,
)

THREAD_JOIN_TIMEOUT_S = 10
_KINDS = ("source", "input_ack", "result")
_ROLES = {"source": 2, "collector": 1}


def _instrument(operation, metrics, profile_path=None):
    profiler = (
        python_profile.Profile(timer=time.thread_time, bias=0.0)
        if profile_path is not None
        else None
    )
    started = time.thread_time_ns()
    try:
        if profiler is None:
            operation()
        else:
            profiler.runcall(operation)
    finally:
        metrics["cpu_ns"] = time.thread_time_ns() - started
        if profiler is not None:
            profiler.dump_stats(str(profile_path))


def _join_paced(threads, stop, deadline_ns):
    while any(thread.is_alive() for thread in threads):
        if stop.is_set():
            deadline_ns = min(
                deadline_ns, time.perf_counter_ns() + int(THREAD_JOIN_TIMEOUT_S * 1e9)
            )
        remaining = (deadline_ns - time.perf_counter_ns()) / 1e9
        if remaining <= 0:
            raise FatalAuditCleanupError(
                "paced capture thread cannot join; process must exit without closing active streams"
            )
        for thread in threads:
            if thread.is_alive():
                thread.join(min(0.01, remaining))


class _MeasuredTrace(AuditTrace):
    """Wrap the existing actor once; do not implement another write path."""

    def __init__(self, directory, *, profile, **kwargs):
        super().__init__(directory, **kwargs)
        self.actor = {"cpu_ns": None}
        self.profile = profile

    def _run_writer(self):
        try:
            _instrument(
                super()._run_writer,
                self.actor,
                self.directory / "actor.pstats" if self.profile else None,
            )
        except Exception as error:
            self._record_error("actor profiling", error)


class _CpuMeasuredTrace(_MeasuredTrace):
    """Opt-in only: the uninstrumented class retains its inherited write path."""

    def __init__(self, directory, *, profile, **kwargs):
        super().__init__(directory, profile=profile, **kwargs)
        self.capture_cpu_attribution = CaptureAttribution()

    def write(self, role, kind, payload):
        baseline = super().write
        return self.capture_cpu_attribution.call(role, kind, lambda: baseline(role, kind, payload))


def recount_capture(
    directory: Path, expected_counts: dict[str, int], *, merged_complete: bool | None = None
) -> dict:
    """Independently parse closed streams; never trust writer counters alone."""
    if (
        set(expected_counts) != set(_ROLES)
        or any(type(n) is not int or n < 0 for n in expected_counts.values())
        or sum(expected_counts.values()) > 1_000_000
    ):
        raise ValueError("bounded expected physical counts are required")
    directory = Path(directory)
    merged = directory / "observations.jsonl"
    spools = [directory / f"{r}-observations.jsonl" for r in _ROLES]
    if merged_complete is False and all(path.is_file() for path in spools):
        paths, selection = spools, "preserved_role_spools"
    elif merged.exists():
        paths, selection = (
            [merged],
            "completed_merge" if merged_complete is True else "available_merged_stream",
        )
    else:
        paths, selection = spools, "available_role_spools"
    seen = {role: bytearray(count) for role, count in expected_counts.items()}
    last = {role: (-1, -1, -1, -1) for role in _ROLES}
    kinds, files = dict.fromkeys(_KINDS, 0), {}
    for path in paths:
        digest, size = sha256(), 0
        with path.open("rb") as source:
            while raw := source.readline(2_097_154):
                if len(raw) > 2_097_153 or not raw.endswith(b"\n"):
                    raise ValueError("oversized or incomplete capture line")
                digest.update(raw)
                size += len(raw)
                row = _json(raw)
                meta = row.get("_capture")
                if not isinstance(meta, dict) or set(meta) != {
                    "role",
                    "index",
                    "phase",
                    "scheduled_ns",
                    "started_ns",
                }:
                    raise ValueError("invalid component capture metadata")
                role, index = meta["role"], meta["index"]
                if role not in seen or type(index) is not int or not 0 <= index < len(seen[role]):
                    raise ValueError("capture identity outside intended bounds")
                phase = {"warmup": 0, "measure": 1}.get(meta["phase"], -1)
                stamps = meta["scheduled_ns"], meta["started_ns"]
                if (
                    phase < 0
                    or any(type(n) is not int or n < 0 for n in stamps)
                    or stamps[1] < stamps[0]
                ):
                    raise ValueError("invalid phase or capture clocks")
                if (
                    seen[role][index]
                    or index <= last[role][0]
                    or phase < last[role][1]
                    or stamps[0] < last[role][2]
                    or stamps[1] < last[role][3]
                ):
                    raise ValueError("duplicate or backward per-role capture order")
                expected_kind = _KINDS[index % 2] if role == "source" else "result"
                if row.get("kind") != expected_kind:
                    raise ValueError("kind differs from scheduled physical frame")
                seen[role][index] = 1
                last[role] = index, phase, stamps[0], stamps[1]
                kinds[expected_kind] += 1
        files[path.name] = {"sha256": digest.hexdigest(), "bytes": size}
    counts = {role: sum(bitmap) for role, bitmap in seen.items()}
    return {
        "valid": True,
        "input_selection": selection,
        "counts": counts,
        "kind_counts": kinds,
        "files": files,
        "frame_set_sha256": {role: sha256(bits).hexdigest() for role, bits in seen.items()},
        "complete_planned": counts == expected_counts,
    }


def run_capture_benchmark(
    templates_path: Path,
    output_dir: Path,
    *,
    rate=2500,
    warmup_seconds=5,
    measure_seconds=30,
    audit_writer_mode="shared",
    audit_buffer_bytes=8192,
    max_records=1_000_000,
    profile=False,
    profile_role="source",
    capture_cpu_spans=False,
) -> dict:
    """Run one idealized 2r/r component treatment, retaining invalid attempts."""
    templates_path, output_dir = Path(templates_path), Path(output_dir)
    mode = validate_writer_mode(audit_writer_mode)
    buffer = validate_audit_buffer_bytes(audit_buffer_bytes)
    if (
        type(profile) is not bool
        or type(capture_cpu_spans) is not bool
        or type(max_records) is not int
        or not 1 <= max_records <= 1_000_000
    ):
        raise ValueError(
            "profile/capture_cpu_spans must be boolean and physical frame cap within [1,1000000]"
        )
    if (
        profile_role not in ("source", "collector", "actor")
        or profile
        and profile_role == "actor"
        and mode != "queued"
    ):
        raise ValueError("profile_role must be source/collector, or actor in queued mode")
    warm, measured = validate_limits(rate, warmup_seconds, measure_seconds, 1, 1, max_records)
    logical_counts = [
        Fraction(str(seconds)) * rate for seconds in (warmup_seconds, measure_seconds)
    ]
    if any(count.denominator != 1 for count in logical_counts):
        raise ValueError("phase durations must contain whole logical occurrences")
    warm, measured = (int(count) for count in logical_counts)
    if 3 * (warm + measured) > max_records or warmup_seconds + measure_seconds > 600:
        raise ValueError("total physical frame/duration bound exceeded")
    if output_dir.exists():
        raise FileExistsError("capture component output already exists")
    if templates_path.stat().st_size > 65536:
        raise ValueError("capture templates exceed 64 KiB")
    with templates_path.open("rb") as source:
        raw = source.read(65537)
    if len(raw) > 65536:
        raise ValueError("capture templates exceed 64 KiB")
    templates = _json(raw)
    if set(templates) != set(_KINDS) or any(
        not isinstance(payload, dict) or {"kind", "_capture"} & payload.keys()
        for payload in templates.values()
    ):
        raise ValueError("exactly three untagged capture templates are required")
    planned = {role: factor * (warm + measured) for role, factor in _ROLES.items()}
    states = {role: bytearray(count) for role, count in planned.items()}
    starts = {role: array("Q", [0]) * count for role, count in planned.items()}
    roles = {role: {"cpu_ns": None} for role in _ROLES}
    output_dir.mkdir(parents=True)
    snapshot, source_tree, hardware = (
        _snapshot_reproducibility(output_dir),
        _source_snapshot(),
        _runtime(),
    )
    hardware["affinity"] = (
        psutil.Process().cpu_affinity() if hasattr(psutil.Process(), "cpu_affinity") else None
    )
    config = {
        "rate": rate,
        "warmup_seconds": warmup_seconds,
        "measure_seconds": measure_seconds,
        "audit_writer_mode": mode,
        "audit_buffer_bytes": buffer,
        "max_records": max_records,
        "profile": profile,
        "profile_role": profile_role if profile else None,
        "profile_backend": "stdlib.profile.Profile" if profile else None,
        "profile_timer": "time.thread_time" if profile else None,
        "profile_bias": 0.0 if profile else None,
        "capture_cpu_spans": capture_cpu_spans,
        "physical_rates": {r: rate * f for r, f in _ROLES.items()},
    }
    trace_class = _CpuMeasuredTrace if capture_cpu_spans else _MeasuredTrace
    trace = trace_class(
        output_dir, profile=profile and profile_role == "actor", mode=mode, buffer_bytes=buffer
    )
    gc_trace = GCPauseTrace(suspend_cyclic_gc=True)
    gc_thresholds = gc.get_threshold()
    stop, go, errors, threads = threading.Event(), threading.Event(), [], []
    ready = {role: threading.Event() for role in _ROLES}
    start_ns = time.perf_counter_ns() + 100_000_000
    measure_start = start_ns + int(warmup_seconds * 1e9)
    end_ns = measure_start + int(measure_seconds * 1e9)

    def work(role):
        ready[role].set()
        go.wait()
        factor, physical_rate = _ROLES[role], rate * _ROLES[role]
        for phase, count, origin, end, offset in (
            ("warmup", warm * factor, start_ns, measure_start, 0),
            ("measure", measured * factor, measure_start, end_ns, warm * factor),
        ):
            for local in range(count):
                index, scheduled = offset + local, origin + local * 1_000_000_000 // physical_rate
                _wait_until(scheduled, stop)
                if stop.is_set():
                    return
                if time.perf_counter_ns() >= end:
                    break
                started = time.perf_counter_ns()
                starts[role][index], states[role][index] = started, 2
                kind = _KINDS[index % 2] if role == "source" else "result"
                trace.write(
                    role,
                    kind,
                    {
                        **templates[kind],
                        "_capture": {
                            "role": role,
                            "index": index,
                            "phase": phase,
                            "scheduled_ns": scheduled,
                            "started_ns": started,
                        },
                    },
                )
                states[role][index] = 1

    def run_role(role):
        try:
            _instrument(
                lambda: work(role),
                roles[role],
                output_dir / f"{role}.pstats" if profile and profile_role == role else None,
            )
        except Exception as error:
            errors.append(error)
            stop.set()

    process_started, before_close = time.process_time_ns(), None
    close_timing = {
        "started_ns": None,
        "finished_ns": None,
        "scope": "stream close, queued drain and optional spool merge outside paced phase",
    }

    def finish_capture(error=None):
        close_timing["started_ns"] = time.perf_counter_ns()
        try:
            trace.__exit__(
                type(error) if error else None, error, error.__traceback__ if error else None
            )
        finally:
            close_timing["finished_ns"] = time.perf_counter_ns()

    try:
        trace.__enter__()
        gc_trace.__enter__()
        try:
            for role in _ROLES:
                thread = threading.Thread(
                    target=run_role, args=(role,), name=f"capture-{role}", daemon=True
                )
                threads.append(thread)
                thread.start()
            if not all(event.wait(timeout=1) for event in ready.values()):
                raise RuntimeError("paced capture threads did not become ready")
            start_ns = time.perf_counter_ns() + 100_000_000
            measure_start = start_ns + int(warmup_seconds * 1e9)
            end_ns = measure_start + int(measure_seconds * 1e9)
            go.set()
            _join_paced(threads, stop, end_ns + int(THREAD_JOIN_TIMEOUT_S * 1e9))
            _wait_until(end_ns, stop)
            before_close = {"observed_ns": time.perf_counter_ns(), "audit_io": trace.summary()}
        except BaseException as error:
            stop.set()
            go.set()
            if isinstance(error, FatalAuditCleanupError):
                raise
            _join_paced(threads, stop, time.perf_counter_ns() + int(THREAD_JOIN_TIMEOUT_S * 1e9))
            if not isinstance(error, Exception):
                finish_capture(error)
                raise
            errors.append(error)
        finally:
            stop.set()
            go.set()
            gc_trace.close()
        finish_capture(errors[0] if errors else None)
    except FatalAuditCleanupError:
        raise
    except Exception as error:
        errors.append(error)
    finally:
        gc_trace.close()
    process_cpu_ns = time.process_time_ns() - process_started
    audit = trace.summary()
    attribution_helper = getattr(trace, "capture_cpu_attribution", None)
    attribution = attribution_helper.summary() if attribution_helper is not None else None
    try:
        recount = recount_capture(output_dir, planned, merged_complete=audit["capture_complete"])
    except (OSError, ValueError, TypeError) as error:
        recount = {"valid": False, "error": f"{type(error).__name__}: {error}"}
    for role, factor in _ROLES.items():
        bitmap = states[role]
        roles[role].update(
            scheduled=len(bitmap),
            admitted=bitmap.count(1),
            failed=bitmap.count(2),
            unsent=bitmap.count(0),
        )
        roles[role]["arrival_fidelity"] = summarize_arrivals(
            (
                (
                    measure_start + i * 1_000_000_000 // (rate * factor),
                    starts[role][warm * factor + i] or None,
                )
                for i in range(measured * factor)
            ),
            expected_rate=rate * factor,
            measure_start_ns=measure_start,
            measure_end_ns=end_ns,
        )
    source_unchanged = source_tree == _source_snapshot()
    logical = dict.fromkeys(("complete", "partial", "failed_without_admission", "unsent"), 0)
    for values in zip(
        states["source"][::2], states["source"][1::2], states["collector"], strict=True
    ):
        status = (
            "complete"
            if all(v == 1 for v in values)
            else "partial"
            if 1 in values
            else "failed_without_admission"
            if 2 in values
            else "unsent"
        )
        logical[status] += 1
    logical["scheduled"] = warm + measured
    exact_sets = recount["valid"] and all(
        recount["frame_set_sha256"][role]
        == sha256(bytes(value == 1 for value in bitmap)).hexdigest()
        for role, bitmap in states.items()
    )
    valid = (
        audit["capture_complete"]
        and not errors
        and exact_sets
        and source_unchanged
        and (attribution is None or attribution["valid"])
    )
    report = {
        "format_version": 1,
        "raw_schema": "capture_component_v1",
        "config": config,
        "capture_valid": valid,
        "service_rate_evidence_valid": valid
        and not profile
        and not capture_cpu_spans
        and all(
            r["failed"] == r["unsent"] == 0 and r["arrival_fidelity"]["valid"]
            for r in roles.values()
        ),
        "roles": roles,
        "logical": logical,
        "actor": trace.actor,
        "audit_io": audit,
        "capture_cpu_attribution": attribution,
        "before_close": before_close,
        "close_timing": close_timing,
        "recount": recount,
        "errors": [f"{type(e).__name__}: {e}" for e in errors],
        "source_gc": {
            **gc_trace.summary(),
            "thresholds_at_start": gc_thresholds,
            "thresholds_at_finish": gc.get_threshold(),
        },
        "process_cpu_ns": process_cpu_ns,
        "source_tree_unchanged": source_unchanged,
        "measurement": {
            "start_ns": start_ns,
            "measure_start_ns": measure_start,
            "measure_end_ns": end_ns,
        },
        "templates": {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)},
        "reproducibility": snapshot,
        "source_tree": source_tree,
        "hardware": hardware,
        "config_sha256": sha256(canonical_json(config)).hexdigest(),
        "hardware_sha256": sha256(canonical_json(hardware)).hexdigest(),
        "scope": "Idealized independent uniform physical frame schedules at 2r/r; admission-rate evidence with eventual closed conservation, NOT in-window writer-persistence or serving capacity; no causal ACK, model, Kafka or fsync; process CPU includes close/drain/merge lifecycle; profile runs diagnosis-only; bounded O(physical frames) state",
    }
    write_json(output_dir / "summary.json", report)
    return report
