# Spec 018: precise absolute source pacing

Status: specified; a separate pilot evaluates this change with GC policy unchanged.

The installed Kafka Python client converts poll timeouts to integer milliseconds. A 400-microsecond arrival interval therefore must not use a fractional `producer.poll` timeout as its timer. On Python 3.12 Windows, explicit `time.sleep` uses the supported high-resolution wait implementation; OS scheduling can still make it late.

- **PACE-1:** Wait against the original absolute monotonic scheduled time, using positive `time.sleep(min(remaining_seconds, 0.01))`. Service delivery callbacks through `producer.poll(0)` before each wait chunk and recompute remaining time after callback execution. Never sleep a negative interval or send before the scheduled instant.
- **PACE-2:** Stop requests are checked before callback service and before sleep. Wait chunks are bounded to 10 ms for responsiveness. The helper neither changes the schedule nor extends an epoch TTL.
- **PACE-3:** Preserve the existing phase-end check: if a delayed caller reaches the end of its source phase, leave the occurrence unsent and retain the strict invalid-claim result. Do not count drain completions as window throughput or extend the measurement window to hide source misses.
- **PACE-4:** GC diagnostics remain enabled without changing collection policy for this isolated increment. Compare a new pilot; preserve earlier invalid pilots and their source snapshots.

Acceptance uses fake clocks to verify a positive 400-microsecond sleep with only zero-timeout polls, no early arrival, stop handling and oversleep without resetting the absolute target. Actual jitter requires a separately recorded real run, not fake-clock timing claims.

Primary references: [CPython 3.12 sleep implementation contract](https://docs.python.org/3.12/library/time.html#time.sleep), [Kafka client v2.16.2 timeout conversion](https://github.com/confluentinc/confluent-kafka-python/blob/v2.16.2/src/confluent_kafka/src/confluent_kafka.h).
