"""Shared bounded client settings and explicit development topic provisioning."""

import re
from dataclasses import dataclass

from confluent_kafka import TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic

from ctr_platform.wire import SourcePosition


def message_positions(messages, expected_topic: str) -> tuple[list[SourcePosition], dict]:
    """Validate delivered order and compute each partition's next safe offset.

    Callers must finish every disposition in the serial batch before committing
    this map. Kafka can legitimately have gaps between delivered offsets.
    """
    positions = []
    next_offsets: dict[tuple[str, int], int] = {}
    for message in messages:
        if message.error() is not None:
            raise RuntimeError(f"Kafka input error: {message.error()}")
        source = SourcePosition(message.topic(), message.partition(), message.offset())
        if source.topic != expected_topic:
            raise ValueError("batch contains a different input topic")
        partition = (source.topic, source.partition)
        if partition in next_offsets and source.offset < next_offsets[partition]:
            raise ValueError("delivered partition offsets must increase strictly")
        if source.offset == 2**63 - 1:
            raise ValueError("next commit offset is outside the Kafka integer range")
        next_offsets[partition] = source.offset + 1
        positions.append(source)
    return positions, next_offsets


def commit_processed(consumer, next_offsets: dict[tuple[str, int], int]) -> None:
    """Commit a fully processed serial prefix and verify every partition result."""
    if not next_offsets:
        return
    offsets = [
        TopicPartition(topic, partition, offset)
        for (topic, partition), offset in sorted(next_offsets.items())
    ]
    committed = consumer.commit(offsets=offsets, asynchronous=False)
    if committed is None or len(committed) != len(offsets):
        raise RuntimeError("synchronous commit returned incomplete results")
    seen = set()
    for position in committed:
        if position.error is not None:
            raise RuntimeError(f"partition commit failed: {position.error}")
        key = (position.topic, position.partition)
        if key in seen or next_offsets.get(key) != position.offset:
            raise RuntimeError("synchronous commit returned an unexpected offset")
        seen.add(key)
    if seen != set(next_offsets):
        raise RuntimeError("synchronous commit omitted a processed partition")


def connection_settings(bootstrap_servers: str) -> dict:
    # The local broker is deliberately IPv4-loopback bound. Avoid intermittent
    # Windows localhost -> ::1 connections to an unbound advertised endpoint.
    return {"bootstrap.servers": bootstrap_servers, "broker.address.family": "v4"}


def producer_settings(bootstrap_servers: str, client_id: str, *, linger_ms: int = 1) -> dict:
    return {
        **connection_settings(bootstrap_servers),
        "client.id": client_id,
        "enable.idempotence": True,
        "acks": "all",
        "compression.type": "lz4",
        "linger.ms": linger_ms,
        "queue.buffering.max.kbytes": 32_768,
        "message.timeout.ms": 10_000,
        "allow.auto.create.topics": False,
    }


def consumer_settings(
    bootstrap_servers: str, group_id: str, *, client_id: str | None = None
) -> dict:
    return {
        **connection_settings(bootstrap_servers),
        "group.id": group_id,
        "client.id": client_id or group_id,
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
        "auto.offset.reset": "earliest",
        "allow.auto.create.topics": False,
        "fetch.wait.max.ms": 5,
        "fetch.min.bytes": 1,
        "queued.max.messages.kbytes": 32_768,
        "session.timeout.ms": 10_000,
        "max.poll.interval.ms": 300_000,
        "group.protocol": "classic",
        "partition.assignment.strategy": "cooperative-sticky",
    }


@dataclass(frozen=True)
class TopicSet:
    input: str
    output: str
    dlq: str

    @classmethod
    def named(cls, prefix: str) -> "TopicSet":
        if not isinstance(prefix, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", prefix
        ):
            raise ValueError("topic prefix must be 1-120 safe characters")
        return cls(f"{prefix}.requests", f"{prefix}.results", f"{prefix}.dlq")


def create_topics(bootstrap_servers: str, topics: TopicSet, *, partitions: int = 12) -> None:
    """Create new RF=1 study topics, refusing accidental reuse of earlier data."""
    if type(partitions) is not int or not 1 <= partitions <= 128:
        raise ValueError("partitions must be an integer within [1, 128]")
    names = (topics.input, topics.output, topics.dlq)
    client = AdminClient(connection_settings(bootstrap_servers))
    futures = client.create_topics(
        [
            NewTopic(
                name,
                num_partitions=partitions,
                replication_factor=1,
                config={
                    "retention.ms": "3600000",
                    "retention.bytes": "67108864",
                    "min.insync.replicas": "1",
                    "segment.bytes": "16777216",
                    "segment.ms": "60000",
                },
            )
            for name in names
        ]
    )
    for name in names:
        futures[name].result(timeout=30)


def delete_topics(bootstrap_servers: str, topics: TopicSet) -> None:
    """Delete exactly one explicitly supplied topic set, never a name pattern."""
    if not isinstance(topics, TopicSet):
        raise TypeError("topics must be an explicit TopicSet")
    names = [topics.input, topics.output, topics.dlq]
    if (
        any(
            not isinstance(name, str)
            or name in (".", "..")
            or re.fullmatch(r"[A-Za-z0-9_.-]{1,249}", name) is None
            for name in names
        )
        or len(set(names)) != 3
    ):
        raise ValueError("cleanup requires three distinct explicit topic names")
    client = AdminClient(connection_settings(bootstrap_servers))
    futures = client.delete_topics(names, operation_timeout=30, request_timeout=30)
    failures = []
    for name in names:
        try:
            futures[name].result(timeout=30)
        except Exception as error:
            failures.append(f"{name}: {type(error).__name__}: {error}")
    if failures:
        raise RuntimeError(f"topic cleanup failed: {'; '.join(failures)}")
