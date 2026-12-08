"""Real Kafka replay with same-process monotonic source/collector measurement.

Audit state is intentionally O(intended events), not a memory-constant telemetry
service. Short runs are exploration; they do not establish sustained capacity.
"""

import base64
import gc
import math
import platform
import sys
import threading
import time
import uuid
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from ctr_platform.accounting import Deadline, ScoreIdentity, reconcile
from ctr_platform.arrival import summarize_arrivals
from ctr_platform.artifacts import write_json
from ctr_platform.data import parse_record
from ctr_platform.model import load_bundle
from ctr_platform.trace_io import (
    AuditTrace,
    FatalAuditCleanupError,
    validate_audit_buffer_bytes,
    validate_writer_mode,
)
from ctr_platform.wire import (
    PreparedJobFeatures,
    ScoreJob,
    ScoreResult,
    SourcePosition,
    decode_result,
    encode_job,
)

MAX_PREPARED_CACHE_BYTES = 256 * 1024 * 1024
SOURCE_CLOSE_TIMEOUT_S = 10


def _close_source_producer(producer):
    """The pinned native close releases the GIL, but has no timeout argument."""
    _close_source_client(producer, "source producer", require_accepted=True)


def _close_source_client(client, label, *, require_accepted=False):
    """Bound owned client close; never call the SDK's GIL-holding purge API."""
    errors = []

    def close():
        try:
            accepted = client.close()
            if require_accepted and accepted is not True:
                raise RuntimeError(f"{label} close was not accepted")
        except BaseException as error:
            errors.append(error)

    actor = threading.Thread(target=close, name=f"{label.replace(' ', '-')}-close", daemon=True)
    try:
        actor.start()
    except Exception as error:
        raise FatalAuditCleanupError(f"{label} shutdown actor could not start") from error
    actor.join(timeout=SOURCE_CLOSE_TIMEOUT_S)
    if actor.is_alive():
        raise FatalAuditCleanupError(f"{label} cannot be closed within its shutdown bound")
    if errors:
        # Interrupt/fatal exceptions cannot become a recoverable failed case.
        primary = next((error for error in errors if not isinstance(error, Exception)), errors[0])
        raise primary


def validate_source_encoding_mode(value: str) -> str:
    if not isinstance(value, str) or value not in ("per_record", "prepared"):
        raise ValueError("source_encoding_mode must be per_record or prepared")
    return value


def _prepare_replay(records, bundle, mode: str) -> tuple[list[PreparedJobFeatures], int]:
    prepared = []
    cache_bytes = 0
    for record in records:
        bundle.validate_row(record.features)
        if mode == "prepared":
            features = PreparedJobFeatures(record.features)
            cache_bytes += features.size_bytes
            if cache_bytes > MAX_PREPARED_CACHE_BYTES:
                raise ValueError("prepared feature cache exceeds its byte budget")
            prepared.append(features)
    return prepared, cache_bytes


@dataclass
class SourceEvent:
    event_id: str
    source_id: str
    phase: str
    scheduled_ns: int
    attempted_ns: int | None = None
    sent_ns: int | None = None
    emitted_at_ns: int | None = None
    acked_ns: int | None = None
    enqueue_error: str | None = None
    ack_error: str | None = None
    input_source: SourcePosition | None = None


@dataclass(frozen=True)
class CollectedResult:
    result: ScoreResult
    observed_monotonic_ns: int
    observed_epoch_ns: int


class GCPauseTrace:
    """Bounded, I/O-free source-process GC observations from spec 017."""

    def __init__(self, *, max_events: int = 10_000, suspend_cyclic_gc: bool = False):
        if type(max_events) is not int or not 1 <= max_events <= 100_000:
            raise ValueError("max_events must be within [1,100000]")
        if type(suspend_cyclic_gc) is not bool:
            raise ValueError("suspend_cyclic_gc must be boolean")
        self.max_events = max_events
        self.suspend_cyclic_gc = suspend_cyclic_gc
        self.intervals: list[dict] = []
        self._starts: dict[int, int] = {}
        self._active = False
        self._count = 0
        self._total_ns = 0
        self._max_ns = 0
        self._generations: dict[str, int] = {}
        self._enabled_at_start: bool | None = None
        self._enabled_during: bool | None = None
        self._enabled_at_finish: bool | None = None

    def _observe(self, phase: str, info: dict) -> None:
        stamp = time.perf_counter_ns()
        generation = info["generation"]
        if phase == "start":
            self._starts[generation] = stamp
        elif phase == "stop":
            started = self._starts.pop(generation, None)
            if started is None:
                return
            duration = max(0, stamp - started)
            self._count += 1
            self._total_ns += duration
            self._max_ns = max(self._max_ns, duration)
            key = str(generation)
            self._generations[key] = self._generations.get(key, 0) + 1
            if len(self.intervals) < self.max_events:
                self.intervals.append(
                    {
                        "generation": generation,
                        "start_monotonic_ns": started,
                        "end_monotonic_ns": stamp,
                        "duration_ns": duration,
                        "collected": info.get("collected", 0),
                        "uncollectable": info.get("uncollectable", 0),
                    }
                )

    def __enter__(self):
        if self._active:
            raise RuntimeError("GC diagnostics already active")
        self._enabled_at_start = gc.isenabled()
        if self.suspend_cyclic_gc:
            gc.disable()
        self._enabled_during = gc.isenabled()
        gc.callbacks.append(self._observe)
        self._active = True
        return self

    def close(self) -> None:
        if self._active:
            # Remove only our bound method, preserving unrelated callback changes.
            try:
                gc.callbacks.remove(self._observe)
            except ValueError:
                pass
            self._active = False
            if self.suspend_cyclic_gc:
                if self._enabled_at_start:
                    gc.enable()
                else:
                    gc.disable()
            self._enabled_at_finish = gc.isenabled()

    def __exit__(self, _exception_type, _exception, _traceback) -> None:
        self.close()

    def summary(self) -> dict:
        return {
            "collection_count": self._count,
            "captured_intervals": len(self.intervals),
            "dropped_intervals": self._count - len(self.intervals),
            "max_pause_ns": self._max_ns,
            "total_pause_ns": self._total_ns,
            "generation_counts": dict(self._generations),
            "enabled_at_start": self._enabled_at_start,
            "enabled_during": self._enabled_during,
            "enabled_at_finish": self._enabled_at_finish,
            "policy": "suspend_cyclic_gc_in_bounded_source_audit"
            if self.suspend_cyclic_gc
            else "diagnostic_only",
            "scope": "GC callback intervals in the shared source/collector process; workers untouched",
        }


def _quantiles_ns(values: list[int]) -> dict:
    ordered = sorted(values)
    return {
        f"p{int(100 * fraction)}": ordered[max(0, math.ceil(fraction * len(ordered)) - 1)] / 1e6
        if ordered
        else None
        for fraction in (0.5, 0.95, 0.99)
    }


def _distribution(values: list[int] | list[float]) -> dict:
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": math.fsum(ordered) / len(ordered) if ordered else None,
        "p50": ordered[math.ceil(0.5 * len(ordered)) - 1] if ordered else None,
        "p95": ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None,
        "min": ordered[0] if ordered else None,
        "max": ordered[-1] if ordered else None,
    }


def _snapshot_reproducibility(output_dir: Path) -> dict:
    """Keep the actual on-disk code/lock bytes, not an assumed Git revision."""
    from confluent_kafka import libversion

    package_dir = Path(__file__).resolve().parent
    project_dir = package_dir.parent
    files = sorted(package_dir.glob("*.py")) + [
        project_dir / "uv.lock",
        project_dir / "pyproject.toml",
    ]
    fingerprints = {}
    for source in files:
        relative = source.relative_to(project_dir)
        if not source.is_file():
            fingerprints[relative.as_posix()] = {"available": False}
            continue
        content = source.read_bytes()
        target = output_dir / "source_snapshot" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as copied:
            copied.write(content)
        fingerprints[relative.as_posix()] = {
            "sha256": sha256(content).hexdigest(),
            "snapshot": target.relative_to(output_dir).as_posix(),
        }
    packages = {}
    for name in (
        "confluent-kafka",
        "numpy",
        "scipy",
        "scikit-learn",
        "xgboost",
        "pyarrow",
        "psutil",
    ):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {
        "runtime": {
            "python": sys.version,
            "executable": sys.executable,
            "implementation": platform.python_implementation(),
            "platform": platform.platform(),
            "packages": packages,
            "librdkafka": libversion()[0],
        },
        "source_files": fingerprints,
        "scope": "on-disk source/lock snapshot before warm-up; assumes files unchanged since module/worker import",
    }


def summarize(
    events: list[SourceEvent],
    observations: list[CollectedResult],
    *,
    run_id: str,
    bundle_id: str,
    measure_start_ns: int,
    measure_end_ns: int,
    ttl_ns: int,
    expected_rate: int | None = None,
) -> dict:
    """Reconcile a bounded run; epoch audit and monotonic goodput stay distinct."""
    if measure_end_ns <= measure_start_ns or ttl_ns <= 0:
        raise ValueError("measurement duration and TTL must be positive")
    sources = {event.event_id: event for event in events}
    if len(sources) != len(events):
        raise ValueError("intended occurrence IDs must be unique")
    grouped: dict[str, list[CollectedResult]] = defaultdict(list)
    errors = []
    foreign = 0
    for observed in observations:
        result = observed.result
        if result.identity.run_id != run_id:
            foreign += 1
            continue
        source = sources.get(result.identity.event_id)
        if source is None or source.sent_ns is None or source.emitted_at_ns is None:
            errors.append(f"unknown or unsent result identity: {result.identity.event_id}")
            continue
        expected = ScoreIdentity(run_id, source.event_id, bundle_id)
        if result.identity != expected or result.deadline != Deadline(source.emitted_at_ns, ttl_ns):
            errors.append(f"result metadata mismatch: {source.event_id}")
            continue
        if source.input_source is not None and source.input_source != result.source:
            errors.append(f"Kafka source position mismatch: {source.event_id}")
            continue
        if observed.observed_monotonic_ns < source.sent_ns:
            errors.append(f"negative monotonic latency: {source.event_id}")
            continue
        grouped[source.event_id].append(observed)

    measured = [event for event in events if event.phase == "measure"]
    counts = {
        "scheduled": len(measured),
        "attempted": sum(
            event.attempted_ns is not None or event.sent_ns is not None for event in measured
        ),
        "sent": sum(event.sent_ns is not None for event in measured),
        "input_acknowledged": sum(event.acked_ns is not None for event in measured),
        "unsent": sum(event.sent_ns is None for event in measured),
        "enqueue_failed": sum(event.enqueue_error is not None for event in measured),
        "producer_errors": sum(event.ack_error is not None for event in measured),
        "completed": 0,
        "timely": 0,
        "goodput_completions": 0,
        "window_completions": 0,
        "expired": 0,
        "invalid": 0,
        "duplicate_scores": 0,
        "mixed_outcomes": 0,
        "foreign_results": foreign,
    }
    missing_acknowledged = []
    unknown_ack = []
    latencies = []
    batch_sizes: list[int] = []
    amortized_scoring: list[float] = []
    for event in events:
        attempts = grouped[event.event_id]
        invalids = [attempt for attempt in attempts if attempt.result.status == "invalid"]
        audit_attempts = []
        try:
            for attempt in attempts:
                if attempt.result.status != "invalid":
                    audit_attempts.append(attempt.result.to_observation(attempt.observed_epoch_ns))
            state = reconcile(
                ScoreIdentity(run_id, event.event_id, bundle_id),
                Deadline(event.emitted_at_ns or 0, ttl_ns),
                audit_attempts,
            )
        except (TypeError, ValueError) as error:
            errors.append(f"{event.event_id}: {error}")
            continue
        if event.phase != "measure":
            continue
        if event.sent_ns is not None and event.acked_ns is None:
            unknown_ack.append(event.event_id)
        if event.acked_ns is not None and not attempts:
            missing_acknowledged.append(event.event_id)
        if invalids:
            counts["invalid"] += 1
            errors.append(f"invalid terminal result: {event.event_id}")
        counts["duplicate_scores"] += state.duplicate_scores
        counts["mixed_outcomes"] += int(state.mixed_outcomes)
        if state.state == "expired":
            counts["expired"] += 1
        scored = [attempt for attempt in attempts if attempt.result.status == "scored"]
        if not scored:
            continue
        first = min(scored, key=lambda attempt: attempt.observed_monotonic_ns)
        batch_sizes.append(first.result.batch_size)
        amortized_scoring.append(first.result.scoring_ns / first.result.batch_size)
        latency = first.observed_monotonic_ns - event.sent_ns
        latencies.append(latency)
        counts["completed"] += 1
        timely = latency <= ttl_ns
        counts["timely"] += int(timely)
        if measure_start_ns <= first.observed_monotonic_ns < measure_end_ns:
            counts["window_completions"] += 1
            counts["goodput_completions"] += int(timely)

    duration_seconds = (measure_end_ns - measure_start_ns) / 1e9
    lateness = [
        max(0, event.sent_ns - event.scheduled_ns)
        for event in measured
        if event.sent_ns is not None
    ]
    arrival = summarize_arrivals(
        ((event.scheduled_ns, event.sent_ns) for event in measured),
        expected_rate=expected_rate,
        measure_start_ns=measure_start_ns,
        measure_end_ns=measure_end_ns,
    )
    delivery_valid = not errors and not missing_acknowledged and not unknown_ack
    return {
        "counts": counts,
        "rates_per_second": {
            "scheduled": counts["scheduled"] / duration_seconds,
            "attempted": counts["attempted"] / duration_seconds,
            "sent": counts["sent"] / duration_seconds,
            "input_acknowledged_cohort": counts["input_acknowledged"] / duration_seconds,
            "completed_in_window": counts["window_completions"] / duration_seconds,
            "deadline_valid_goodput": counts["goodput_completions"] / duration_seconds,
        },
        "service_deadline_success": counts["timely"] / counts["sent"] if counts["sent"] else None,
        "workload_fulfillment": counts["timely"] / counts["scheduled"]
        if counts["scheduled"]
        else None,
        "latency_ms": _quantiles_ns(latencies),
        "latency_population": "unique measured-phase scores observed by bounded drain; includes late scores",
        "window_population": "measurement-cohort IDs observed in the window; warm-up IDs excluded",
        "scheduling_lateness_ms": _quantiles_ns(lateness),
        "measured_result_telemetry": {
            "population": "earliest unique measured-phase scored result; includes late/drain scores",
            "weighting": "one observation per scored record; not a batch histogram",
            "realized_batch_size": {"unit": "records", **_distribution(batch_sizes)},
            "combined_transform_inference_ns_per_prediction": {
                "unit": "ns/prediction",
                **_distribution(amortized_scoring),
            },
            "timing_scope": "shared feature transform plus inference, divided by reported batch size; not native prediction only",
        },
        "missing_acknowledged_ids": sorted(missing_acknowledged),
        "unknown_ack_ids": sorted(unknown_ack),
        "audit_errors": sorted(errors),
        "delivery_accounting_valid": delivery_valid,
        "arrival_fidelity": arrival,
        "claim_valid": delivery_valid and arrival["valid"],
    }


def validate_limits(
    rate, warmup_seconds, measure_seconds, drain_seconds, ttl_ms, max_records
) -> tuple[int, int]:
    if type(rate) is not int or rate < 1:
        raise ValueError("rate must be a positive integer")
    for name, value, allow_zero in (
        ("warmup_seconds", warmup_seconds, True),
        ("measure_seconds", measure_seconds, False),
        ("drain_seconds", drain_seconds, False),
        ("ttl_ms", ttl_ms, False),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"{name} must be finite")
        if value < 0 or (not allow_zero and value == 0):
            raise ValueError(f"{name} must be {'nonnegative' if allow_zero else 'positive'}")
    if type(max_records) is not int or not 1 <= max_records <= 2_000_000:
        raise ValueError("max_records must be within [1,2000000]")
    warm_count, measure_count = int(rate * warmup_seconds), int(rate * measure_seconds)
    if measure_count < 1 or warm_count + measure_count > max_records or int(ttl_ms * 1e6) < 1:
        raise ValueError("run must contain measured events and fit the intended-record/TTL limits")
    return warm_count, measure_count


def validate_source_poll_tail_ns(value: object) -> int:
    """Bound the opt-in native-poll tail threshold, not callback runtime."""
    if type(value) is not int or not 0 <= value <= 1_000_000:
        raise ValueError("source_poll_tail_ns must be an integer within [0,1000000]")
    return value


def _wait_until(
    scheduled_ns: int,
    stop: threading.Event,
    producer=None,
    *,
    clock=time.perf_counter_ns,
    sleep=time.sleep,
    poll_tail_ns: int = 0,
) -> bool:
    """Wait for the original target; an opt-in tail services native callbacks.

    The tail is an entry threshold, not a bound on callbacks or OS preemption.
    Zero preserves the legacy clock/poll/sleep sequence.
    """
    poll_tail_ns = validate_source_poll_tail_ns(poll_tail_ns)
    if poll_tail_ns and producer is None:
        raise ValueError("positive source poll tail requires a producer")
    while not stop.is_set():
        if scheduled_ns - clock() <= 0:
            return True
        if producer is not None:
            producer.poll(0)
        remaining_ns = scheduled_ns - clock()
        if stop.is_set():
            return False
        if remaining_ns > poll_tail_ns:
            sleep(min((remaining_ns - poll_tail_ns) / 1e9, 0.01))
    return False


def run_benchmark(
    data: Path,
    bundle_path: Path,
    bootstrap_servers: str,
    input_topic: str,
    output_topic: str,
    output_dir: Path,
    *,
    rate: int = 2000,
    warmup_seconds: float = 3,
    measure_seconds: float = 10,
    drain_seconds: float = 5,
    ttl_ms: float = 250,
    max_records: int = 1_000_000,
    audit_writer_mode: str = "shared",
    audit_buffer_bytes: int = 8192,
    source_encoding_mode: str = "per_record",
    source_poll_tail_ns: int = 0,
    on_capture_closed=None,
) -> dict:
    """Replay canonical real feature rows through Kafka; caller starts workers."""
    from confluent_kafka import Consumer, Producer

    from ctr_platform.kafka import consumer_settings, producer_settings

    audit_writer_mode = validate_writer_mode(audit_writer_mode)
    audit_buffer_bytes = validate_audit_buffer_bytes(audit_buffer_bytes)
    source_encoding_mode = validate_source_encoding_mode(source_encoding_mode)
    source_poll_tail_ns = validate_source_poll_tail_ns(source_poll_tail_ns)
    if on_capture_closed is not None and not callable(on_capture_closed):
        raise ValueError("on_capture_closed must be callable")
    warm_count, measure_count = validate_limits(
        rate,
        warmup_seconds,
        measure_seconds,
        drain_seconds,
        ttl_ms,
        max_records,
    )
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError(f"benchmark output exists: {output_dir}")
    bundle = load_bundle(bundle_path)
    digest = sha256()
    records = []
    source_ids = set()
    with Path(data).open("rb") as stream:
        for line_number, raw in enumerate(stream, 1):
            digest.update(raw)
            try:
                record = parse_record(raw)
                if record.event_id in source_ids:
                    raise ValueError("duplicate source ID")
                if records and record.event_time < records[-1].event_time:
                    raise ValueError("source is not chronological")
            except (ValueError, TypeError) as error:
                raise ValueError(f"source line {line_number}: {error}") from error
            records.append(record)
            source_ids.add(record.event_id)
            if len(records) > max_records:
                raise ValueError("source corpus exceeds the explicit record bound")
    if not records:
        raise ValueError("source corpus is empty")
    # Validate the whole replay corpus before starting the source clock.
    prepared, cache_bytes = _prepare_replay(records, bundle, source_encoding_mode)
    run_id = uuid.uuid4().hex
    p_settings = producer_settings(bootstrap_servers, f"source-{run_id}")
    c_settings = consumer_settings(bootstrap_servers, f"collector-{run_id}")
    output_dir.mkdir(parents=True)
    reproducibility = _snapshot_reproducibility(output_dir)
    ready, stop = threading.Event(), threading.Event()
    observations: list[CollectedResult] = []
    collector_errors: list[str] = []
    observation_limit = 2 * (warm_count + measure_count) + 1000
    ttl_ns = int(ttl_ms * 1e6)
    # Keep the default pacer invocation compatible with existing three-argument
    # callers/doubles; the new keyword is opt-in only.
    pacer_options = {"poll_tail_ns": source_poll_tail_ns} if source_poll_tail_ns else {}
    events: list[SourceEvent] = []
    gc_diagnostics = GCPauseTrace(suspend_cyclic_gc=True)
    producer = consumer = None
    producer_closed = collector_started = False
    callback_admission = True
    drain_end_ns = None
    closure = {"excluded_delivery_callbacks": 0, "excluded_results_after_drain": 0}

    def close_producer(exception_type=None, exception=None, traceback=None):
        nonlocal producer_closed, callback_admission
        callback_admission = False
        if producer is None or producer_closed:
            return False
        producer_closed = True
        try:
            _close_source_producer(producer)
            closure["producer_closed"] = True
        except BaseException as error:
            closure["producer_closed"] = False
            collector_errors.append(
                f"source producer cleanup failed: {type(error).__name__}: {error}"
            )
            if exception is not None:
                exception.add_note(collector_errors[-1])
            if not isinstance(error, Exception):
                if exception is not None and not isinstance(exception, Exception):
                    exception.add_note(f"source producer cleanup also failed: {error}")
                else:
                    raise
        return False

    def close_unstarted_consumer(exception_type=None, exception=None, traceback=None):
        if consumer is not None and not collector_started:
            try:
                _close_source_client(consumer, "unstarted consumer")
            except BaseException as error:
                collector_errors.append(f"unstarted consumer cleanup failed: {error}")
                if exception is not None:
                    exception.add_note(collector_errors[-1])
                if not isinstance(error, Exception):
                    if exception is None or isinstance(exception, Exception):
                        raise error from exception
        return False

    with ExitStack() as capture_stack:
        producer = Producer(p_settings)
        capture_stack.push(close_producer)
        consumer = Consumer(c_settings)
        capture_stack.push(close_unstarted_consumer)
        trace = capture_stack.enter_context(
            AuditTrace(
                output_dir,
                mode=audit_writer_mode,
                buffer_bytes=audit_buffer_bytes,
                defer_finalize=True,
            )
        )

        def log(kind: str, payload: dict) -> None:
            trace.write("collector" if kind == "result" else "source", kind, payload)

        def collect() -> None:
            try:
                consumer.subscribe([output_topic])
                while not stop.is_set():
                    message = consumer.poll(0.05)
                    if not ready.is_set() and consumer.assignment():
                        ready.set()
                    if message is None:
                        continue
                    observed_mono, observed_epoch = time.perf_counter_ns(), time.time_ns()
                    if message.error():
                        raise RuntimeError(str(message.error()))
                    if drain_end_ns is not None and observed_mono > drain_end_ns:
                        closure["excluded_results_after_drain"] += 1
                        continue
                    payload = message.value()
                    log(
                        "result",
                        {
                            "observed_monotonic_ns": observed_mono,
                            "observed_epoch_ns": observed_epoch,
                            "payload_b64": base64.b64encode(payload or b"").decode("ascii"),
                        },
                    )
                    try:
                        result = decode_result(payload)
                    except (TypeError, ValueError) as error:
                        collector_errors.append(f"invalid result wire: {error}")
                        if len(collector_errors) > 100:
                            raise RuntimeError("collector error evidence bound exceeded") from error
                        continue
                    if result.identity.run_id != run_id:
                        # Retain/count foreign results without unbounded in-memory state.
                        foreign_count[0] += 1
                        continue
                    observations.append(CollectedResult(result, observed_mono, observed_epoch))
                    if len(observations) > observation_limit:
                        raise RuntimeError("collector observation bound exceeded")
            except Exception as error:
                collector_errors.append(f"collector failed: {error}")
                stop.set()
            finally:
                try:
                    consumer.close()
                except Exception as error:
                    collector_errors.append(f"collector cleanup failed: {error}")
                    stop.set()

        foreign_count = [0]
        collector = threading.Thread(target=collect, name="kafka-result-collector", daemon=True)
        collector.start()
        collector_started = True
        try:
            if not ready.wait(timeout=15) or stop.is_set():
                raise RuntimeError(f"collector did not become ready: {collector_errors}")
            for phase, count, phase_start in (
                ("warmup", warm_count, 0),
                ("measure", measure_count, int(warmup_seconds * 1e9)),
            ):
                for index in range(count):
                    occurrence = len(events)
                    source = records[occurrence % len(records)]
                    events.append(
                        SourceEvent(
                            event_id=f"{run_id}-{occurrence}",
                            source_id=source.event_id,
                            phase=phase,
                            scheduled_ns=phase_start + index * 1_000_000_000 // rate,
                        )
                    )

            # Large audit preallocation must not consume the declared warm-up.
            gc_diagnostics.__enter__()
            start_ns = time.perf_counter_ns() + 100_000_000
            measure_start_ns = start_ns + int(warmup_seconds * 1e9)
            measure_end_ns = measure_start_ns + int(measure_seconds * 1e9)
            drain_end_ns = measure_end_ns + int(drain_seconds * 1e9)
            paired_clock = {"epoch_ns": time.time_ns(), "monotonic_ns": time.perf_counter_ns()}

            def acknowledged(error, message, event: SourceEvent) -> None:
                observed_ns = time.perf_counter_ns()
                if not callback_admission or observed_ns > drain_end_ns:
                    closure["excluded_delivery_callbacks"] += 1
                    return
                if error is None:
                    event.acked_ns = observed_ns
                    event.input_source = SourcePosition(
                        message.topic(), message.partition(), message.offset()
                    )
                else:
                    event.ack_error = str(error)
                log(
                    "input_ack",
                    {
                        "event_id": event.event_id,
                        "acked_monotonic_ns": event.acked_ns,
                        "error": event.ack_error,
                        "source": event.input_source.to_dict() if event.input_source else None,
                    },
                )

            for occurrence, event in enumerate(events):
                event.scheduled_ns += start_ns
                phase_end = measure_start_ns if event.phase == "warmup" else measure_end_ns
                _wait_until(event.scheduled_ns, stop, producer, **pacer_options)
                if stop.is_set() or time.perf_counter_ns() >= phase_end:
                    log(
                        "source",
                        {
                            "event_id": event.event_id,
                            "source_id": event.source_id,
                            "phase": event.phase,
                            "scheduled_monotonic_ns": event.scheduled_ns,
                            "sent_monotonic_ns": None,
                            "reason": "phase_elapsed_or_collector_stopped",
                        },
                    )
                    continue
                emitted_epoch, sent_mono = time.time_ns(), time.perf_counter_ns()
                event.attempted_ns = sent_mono
                identity = ScoreIdentity(run_id, event.event_id, bundle.bundle_id)
                deadline = Deadline(emitted_epoch, ttl_ns)
                payload = (
                    prepared[occurrence % len(prepared)].encode(identity, deadline)
                    if source_encoding_mode == "prepared"
                    else encode_job(
                        ScoreJob(identity, deadline, records[occurrence % len(records)].features)
                    )
                )
                try:
                    producer.produce(
                        input_topic,
                        # Stable routing across paired runs; run identity stays in the payload.
                        key=str(occurrence).encode(),
                        value=payload,
                        on_delivery=lambda error, message, current=event: acknowledged(
                            error, message, current
                        ),
                    )
                    event.sent_ns, event.emitted_at_ns = sent_mono, emitted_epoch
                except BufferError:
                    event.enqueue_error = "producer_buffer_full"
                log(
                    "source",
                    {
                        "event_id": event.event_id,
                        "source_id": event.source_id,
                        "phase": event.phase,
                        "scheduled_monotonic_ns": event.scheduled_ns,
                        "sent_monotonic_ns": event.sent_ns,
                        "attempted_monotonic_ns": event.attempted_ns,
                        "emitted_at_ns": event.emitted_at_ns,
                        "enqueue_error": event.enqueue_error,
                    },
                )
                producer.poll(0)
            while not stop.is_set() and time.perf_counter_ns() < drain_end_ns:
                producer.poll(min(0.05, max(0, (drain_end_ns - time.perf_counter_ns()) / 1e9)))
            producer.poll(0)
        finally:
            callback_admission = False
            observation_end = {"epoch_ns": time.time_ns(), "monotonic_ns": time.perf_counter_ns()}
            try:
                gc_diagnostics.close()
            finally:
                stop.set()
                collector.join(timeout=10)
                if collector.is_alive():
                    primary = sys.exception()
                    if primary is not None and not isinstance(primary, Exception):
                        primary.add_note("collector also did not stop within its shutdown bound")
                    else:
                        raise FatalAuditCleanupError(
                            "collector did not stop within its shutdown bound"
                        ) from primary
        close_producer()
        for interval in gc_diagnostics.intervals:
            log("gc_pause", interval)

    capture_sealed = {"epoch_ns": time.time_ns(), "monotonic_ns": time.perf_counter_ns()}
    if on_capture_closed is not None:
        on_capture_closed()
    postprocessing_start = {"epoch_ns": time.time_ns(), "monotonic_ns": time.perf_counter_ns()}
    trace.finalize()
    paired_end = {"epoch_ns": time.time_ns(), "monotonic_ns": time.perf_counter_ns()}
    summary = summarize(
        events,
        observations,
        run_id=run_id,
        bundle_id=bundle.bundle_id,
        measure_start_ns=measure_start_ns,
        measure_end_ns=measure_end_ns,
        ttl_ns=ttl_ns,
        expected_rate=rate,
    )
    summary["counts"]["foreign_results"] += foreign_count[0]
    summary["audit_errors"].extend(collector_errors)
    summary["claim_valid"] = summary["claim_valid"] and not collector_errors
    summary.update(
        {
            "format_version": 1,
            "run_id": run_id,
            "bundle_id": bundle.bundle_id,
            "source_gc": gc_diagnostics.summary(),
            "observation_closure": {
                **closure,
                "declared_drain_end_monotonic_ns": drain_end_ns,
                "scope": "Excluded teardown/after-drain callbacks and results never repair timed ACKs or outcomes; original drain and validity gates unchanged",
            },
            "audit_io": trace.summary(),
            "reproducibility": reproducibility,
            "source_sha256": digest.hexdigest(),
            "source_records": len(records),
            "source_encoding": {
                "mode": source_encoding_mode,
                "prepared_rows": len(prepared),
                "cache_bytes": cache_bytes,
                "cache_budget_bytes": MAX_PREPARED_CACHE_BYTES,
                "scope": "Immutable normalized feature bytes only; IDs/deadlines encoded per occurrence before enqueue",
            },
            "source_scope": "whole canonical source replay; no label supplied to workers; repeats are not new ML evidence",
            "source_repeat_factor": len(events) / len(records),
            "config": {
                "rate": rate,
                "warmup_seconds": warmup_seconds,
                "measure_seconds": measure_seconds,
                "drain_seconds": drain_seconds,
                "ttl_ms": ttl_ms,
                "max_records": max_records,
                "audit_writer_mode": audit_writer_mode,
                "audit_buffer_bytes": audit_buffer_bytes,
                "source_encoding_mode": source_encoding_mode,
                "source_poll_tail_ns": source_poll_tail_ns,
                "input_topic": input_topic,
                "output_topic": output_topic,
                "producer": p_settings,
                "collector": c_settings,
            },
            "measurement_clock": {
                "paired_start": paired_clock,
                "paired_end": paired_end,
                "paired_end_scope": "legacy after audit merge, before reconciliation; not observation cutoff",
                "observation_end": observation_end,
                "capture_sealed": capture_sealed,
                "postprocessing_start": postprocessing_start,
                "postprocessing_end_scope": "after reconciliation and summary construction, before summary serialization",
                "epoch_monotonic_drift_ns": (paired_end["epoch_ns"] - paired_clock["epoch_ns"])
                - (paired_end["monotonic_ns"] - paired_clock["monotonic_ns"]),
                "measure_start_monotonic_ns": measure_start_ns,
                "measure_end_monotonic_ns": measure_end_ns,
                "primary_latency": "same-process monotonic send-to-collector",
                "epoch_assumption": "wire auditing assumes stable synchronized producer/worker epoch clocks",
            },
            "warmup": {
                "scheduled": warm_count,
                "sent": sum(
                    event.sent_ns is not None for event in events if event.phase == "warmup"
                ),
            },
            "limitations": [
                "exploratory duration unless independently extended",
                "single collector/source process",
                "O(intended events) audit memory",
                "latency quantiles exclude absent outputs; miss counts reported separately",
            ],
        }
    )
    summary["measurement_clock"]["postprocessing_end"] = {
        "epoch_ns": time.time_ns(),
        "monotonic_ns": time.perf_counter_ns(),
    }
    write_json(output_dir / "summary.json", summary)
    return summary
