"""At-least-once Kafka scoring: one vector batch, durable outputs, safe commit."""

import os
import re
import signal
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Literal

import numpy as np
from confluent_kafka import Consumer, Producer

from ctr_platform.artifacts import canonical_json
from ctr_platform.kafka import (
    commit_processed,
    consumer_settings,
    message_positions,
    producer_settings,
)
from ctr_platform.model import ModelBundle, load_bundle
from ctr_platform.wire import ScoreJob, ScoreResult, decode_job, make_dlq


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    bootstrap_servers: str
    group_id: str
    input_topic: str
    output_topic: str
    dlq_topic: str
    batch_size: int = 64
    batch_wait_ms: float = 5
    ack_timeout_s: float = 10
    scoring_mode: Literal["vectorized", "per_record"] = "vectorized"

    def __post_init__(self) -> None:
        for name in ("bootstrap_servers", "group_id", "input_topic", "output_topic", "dlq_topic"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a nonblank string")
        topics = (self.input_topic, self.output_topic, self.dlq_topic)
        if len(set(topics)) != 3 or any(
            name in (".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]{1,249}", name)
            for name in topics
        ):
            raise ValueError("input, output and DLQ topics must be distinct valid topic names")
        if type(self.batch_size) is not int or not 1 <= self.batch_size <= 1024:
            raise ValueError("batch_size must be an integer within [1, 1024]")
        for name, upper in (("batch_wait_ms", 1000), ("ack_timeout_s", 60)):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(f"{name} must be numeric")
            if not isfinite(value) or not 0 < value <= upper:
                raise ValueError(f"{name} must be finite and within (0, {upper}]")
        if not isinstance(self.scoring_mode, str) or self.scoring_mode not in (
            "vectorized",
            "per_record",
        ):
            raise ValueError("scoring_mode must be vectorized or per_record")


@dataclass(frozen=True, slots=True)
class BatchStats:
    consumed: int = 0
    scored: int = 0
    expired: int = 0
    invalid: int = 0
    dead_lettered: int = 0

    def __add__(self, other: "BatchStats") -> "BatchStats":
        return BatchStats(
            self.consumed + other.consumed,
            self.scored + other.scored,
            self.expired + other.expired,
            self.invalid + other.invalid,
            self.dead_lettered + other.dead_lettered,
        )


def process_batch(
    messages: Sequence,
    bundle: ModelBundle,
    consumer: Consumer,
    producer: Producer,
    config: WorkerConfig,
    *,
    clock_ns: Callable[[], int] = time.time_ns,
    after_outputs_acked: Callable[[], None] | None = None,
) -> BatchStats:
    """Publish every disposition before synchronously advancing input offsets.

    The caller must stop intake after any exception. Some outputs may already be
    durable; replay then creates duplicates, which logical accounting must retain.
    """
    if not messages:
        return BatchStats()
    if len(messages) > config.batch_size:
        raise ValueError("delivered batch exceeds configured maximum")

    positions, next_offsets = message_positions(messages, config.input_topic)

    received_at_ns = clock_ns()
    outputs: list[tuple[str, bytes, bytes] | None] = [None] * len(messages)
    jobs: list[tuple[int, ScoreJob]] = []
    scored = expired = invalid = dead_lettered = 0

    def result_output(
        index: int,
        job: ScoreJob,
        status: str,
        *,
        probability: float | None = None,
        reason: str | None = None,
        scoring_ns: int = 0,
        batch_size: int = 1,
    ) -> None:
        result = ScoreResult(
            identity=job.identity,
            deadline=job.deadline,
            status=status,
            source=positions[index],
            received_at_ns=received_at_ns,
            completed_at_ns=clock_ns(),
            probability=probability,
            reason=reason,
            scoring_ns=scoring_ns,
            batch_size=batch_size,
        )
        key = canonical_json(
            [job.identity.run_id, job.identity.event_id, job.identity.bundle_version]
        )
        outputs[index] = (config.output_topic, key, result.to_bytes())

    for index, message in enumerate(messages):
        payload = message.value()
        try:
            if payload is None:
                raise ValueError("tombstone is not a scoring job")
            job = decode_job(payload, expected_bundle_id=bundle.bundle_id)
            if received_at_ns < job.deadline.emitted_at_ns:
                raise ValueError("worker clock precedes original emission")
        except (ValueError, TypeError, UnicodeError, OverflowError):
            source = positions[index]
            key = canonical_json([source.topic, source.partition, source.offset])
            outputs[index] = (
                config.dlq_topic,
                key,
                make_dlq(payload, source, "invalid_envelope"),
            )
            dead_lettered += 1
            continue
        try:
            bundle.validate_row(job.features)
        except (ValueError, TypeError, OverflowError):
            result_output(index, job, "invalid", reason="feature_contract")
            invalid += 1
            continue
        jobs.append((index, job))

    ready: list[tuple[int, ScoreJob]] = []
    before_scoring_ns = clock_ns()
    for index, job in jobs:
        if before_scoring_ns >= job.deadline.expires_at_ns:
            result_output(index, job, "expired", reason="deadline_expired")
            expired += 1
        else:
            ready.append((index, job))
    if ready:
        groups = [ready] if config.scoring_mode == "vectorized" else [[item] for item in ready]
        for group in groups:
            started = time.perf_counter_ns()
            probabilities = np.asarray(
                bundle.predict([job.features for _, job in group]), dtype=float
            )
            scoring_ns = time.perf_counter_ns() - started
            if (
                probabilities.shape != (len(group),)
                or not np.isfinite(probabilities).all()
                or not ((probabilities >= 0) & (probabilities <= 1)).all()
            ):
                raise RuntimeError("model produced invalid vector probabilities")
            for (index, job), probability in zip(group, probabilities, strict=True):
                result_output(
                    index,
                    job,
                    "scored",
                    probability=float(probability),
                    scoring_ns=scoring_ns,
                    batch_size=len(group),
                )
        scored = len(ready)

    delivery_count = 0
    delivery_errors = []

    def delivered(error, _message) -> None:
        nonlocal delivery_count
        delivery_count += 1
        if error is not None:
            delivery_errors.append(error)

    acknowledgement_deadline = time.monotonic() + config.ack_timeout_s
    for output in outputs:
        if output is None:
            raise RuntimeError("missing disposition for a consumed input")
        topic, key, value = output
        while True:
            if time.monotonic() >= acknowledgement_deadline:
                raise TimeoutError("output acknowledgement budget exhausted during enqueue")
            try:
                producer.produce(topic, key=key, value=value, on_delivery=delivered)
                break
            except BufferError:
                producer.poll(min(0.01, max(0, acknowledgement_deadline - time.monotonic())))
    producer.poll(0)
    remaining = producer.flush(max(0, acknowledgement_deadline - time.monotonic()))
    if delivery_errors:
        raise RuntimeError(f"output delivery failed: {delivery_errors[0]}")
    if remaining or delivery_count != len(outputs) or time.monotonic() > acknowledgement_deadline:
        raise TimeoutError("not every output was acknowledged before the batch deadline")

    if after_outputs_acked is not None:
        after_outputs_acked()
    commit_processed(consumer, next_offsets)
    return BatchStats(len(messages), scored, expired, invalid, dead_lettered)


def run_worker(
    bundle_path: Path | str,
    config: WorkerConfig,
    *,
    max_records: int | None = None,
    ready_file: Path | None = None,
    stop_file: Path | None = None,
    after_outputs_acked: Callable[[], None] | None = None,
) -> BatchStats:
    """Run serial batches; separate processes in the group provide parallelism."""
    if max_records is not None and (type(max_records) is not int or max_records <= 0):
        raise ValueError("max_records must be a positive integer or None")
    if ready_file is not None and ready_file.exists():
        raise FileExistsError(f"readiness destination already exists: {ready_file}")
    bundle = load_bundle(bundle_path)
    bundle.predict([{name: None for name in bundle.feature_schema}])
    consumer_config = consumer_settings(config.bootstrap_servers, config.group_id)
    consumer = Consumer(consumer_config)
    try:
        producer = Producer(
            producer_settings(config.bootstrap_servers, f"{config.group_id}-{os.getpid()}")
        )
    except BaseException:
        consumer.close()
        raise
    stopping = threading.Event()
    old_handlers = {}
    ready_written = False

    def stop(_signum, _frame) -> None:
        stopping.set()

    def assigned(client, partitions) -> None:
        nonlocal ready_written
        client.incremental_assign(partitions)
        if ready_file is not None and not ready_written:
            ready_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = ready_file.with_name(f"{ready_file.name}.{os.getpid()}.tmp")
            temporary.write_bytes(
                canonical_json(
                    {
                        "pid": os.getpid(),
                        "bundle_id": bundle.bundle_id,
                        "assignment": [[item.topic, item.partition] for item in partitions],
                    }
                )
            )
            temporary.replace(ready_file)
            ready_written = True

    totals = BatchStats()
    next_stop_check = 0.0
    try:
        if threading.current_thread() is threading.main_thread():
            for signum in (signal.SIGINT, signal.SIGTERM):
                old_handlers[signum] = signal.signal(signum, stop)
        consumer.subscribe([config.input_topic], on_assign=assigned)
        while not stopping.is_set():
            now = time.monotonic()
            if stop_file is not None and now >= next_stop_check:
                next_stop_check = now + 0.1
                if stop_file.exists():
                    break
            if max_records is not None and totals.consumed >= max_records:
                break
            count = config.batch_size
            if max_records is not None:
                count = min(count, max_records - totals.consumed)
            messages = consumer.consume(num_messages=count, timeout=config.batch_wait_ms / 1000)
            if not messages:
                producer.poll(0)
                continue
            totals += process_batch(
                messages,
                bundle,
                consumer,
                producer,
                config,
                after_outputs_acked=after_outputs_acked,
            )
    finally:
        for signum, previous in old_handlers.items():
            signal.signal(signum, previous)
        consumer.close()  # Auto commits are disabled, including on close.
        producer.flush(0)
    return totals
