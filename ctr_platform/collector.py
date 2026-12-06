"""SQLite-backed Kafka result collector; not the throughput benchmark sink."""

import os
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from confluent_kafka import Consumer

from ctr_platform.artifacts import canonical_json
from ctr_platform.kafka import commit_processed, consumer_settings, message_positions
from ctr_platform.store import ResultStore
from ctr_platform.wire import decode_result


def collect_batch(
    messages: Sequence,
    consumer,
    store: ResultStore,
    *,
    clock_ns: Callable[[], int] = time.time_ns,
    after_stored: Callable[[], None] | None = None,
    expected_topic: str | None = None,
) -> int:
    """Materialise all SQL deliveries, then commit the output Kafka prefix.

    On any exception stop intake. Previously committed SQL rows survive and
    replay safely; malformed Kafka output is never skipped or falsely scored.
    """
    if not messages:
        return 0
    topic = expected_topic if expected_topic is not None else messages[0].topic()
    positions, next_offsets = message_positions(messages, topic)
    results = [decode_result(message.value()) for message in messages]
    for result, position in zip(results, positions, strict=True):
        store.record(result, position, clock_ns())
    if after_stored is not None:
        after_stored()
    commit_processed(consumer, next_offsets)
    return len(messages)


def run_collector(
    database: Path | str,
    bootstrap_servers: str,
    group_id: str,
    output_topic: str,
    *,
    max_records: int | None = None,
    ready_file: Path | None = None,
    stop_file: Path | None = None,
    after_stored_before_commit: Callable[[], None] | None = None,
) -> int:
    """Collect bounded serial batches, retaining all attempts across restarts.

    The returned count is processed Kafka deliveries, including SQL-idempotent
    replays. It is not a count of new rows or completed unique predictions.
    """
    for name, value in (("bootstrap_servers", bootstrap_servers), ("group_id", group_id)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a nonblank string")
    if (
        not isinstance(output_topic, str)
        or output_topic in (".", "..")
        or re.fullmatch(r"[A-Za-z0-9_.-]{1,249}", output_topic) is None
    ):
        raise ValueError("output_topic must be a valid Kafka topic name")
    if max_records is not None and (type(max_records) is not int or max_records <= 0):
        raise ValueError("max_records must be a positive integer or None")
    for marker in (ready_file, stop_file):
        if marker is not None and marker.exists():
            raise FileExistsError(f"collector marker already exists: {marker}")
    settings = consumer_settings(bootstrap_servers, group_id)
    consumer = Consumer(settings)
    ready_written = False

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
                        "group_id": group_id,
                        "assignment": [[item.topic, item.partition] for item in partitions],
                    }
                )
            )
            temporary.replace(ready_file)
            ready_written = True

    processed = 0
    try:
        with ResultStore(database) as store:
            consumer.subscribe([output_topic], on_assign=assigned)
            while max_records is None or processed < max_records:
                if stop_file is not None and stop_file.exists():
                    break
                count = 64 if max_records is None else min(64, max_records - processed)
                messages = consumer.consume(num_messages=count, timeout=0.1)
                processed += collect_batch(
                    messages,
                    consumer,
                    store,
                    after_stored=after_stored_before_commit,
                    expected_topic=output_topic,
                )
    finally:
        consumer.close()  # Both automatic commit and automatic offset storage are disabled.
    return processed
