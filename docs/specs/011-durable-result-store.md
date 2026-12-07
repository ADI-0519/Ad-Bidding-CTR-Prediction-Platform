# Spec 011: durable append-only collector result store

Status: a single-writer SQLite audit sink, not a throughput claim or an atomic
Kafka/SQL transaction. No Kafka polling loop is part of this increment.

## Contract

`ResultStore(path)` is a context manager backed by stdlib SQLite, WAL journaling
and `synchronous=FULL`. `record(result, output_position, observed_at_ns) -> bool`
commits one collector observation before returning. The caller may commit the
Kafka collector offset only **after** this database commit succeeds. A crash
between these commits can replay an output; this is idempotent materialisation,
not end-to-end exactly-once processing.

- STORE-1: Key each delivery by its **output** Kafka topic/partition/offset, not by
  the job's input source position or logical score identity. Store canonical
  `ScoreResult` bytes, original collector observation time, and indexed logical
  identity columns. Keep all distinct output deliveries/attempts.
- STORE-2: A new delivery returns true after durable commit. The same output
  position and identical result bytes returns false and preserves the original
  observation time, even if a later replay is observed after the deadline. A
  different payload or identity at that position raises `ValueError` without
  replacing anything. Retries do not become extra materialised deliveries.
- STORE-3: Validate collector time against worker completion before insertion.
  Use the existing result/domain timestamp guards; reject boolean/non-integer
  timestamps, times before completion and values not representable by SQLite.
  Invalid terminal results are audited too, with the original deadline retained.
- STORE-4: `summary(identity) -> dict` decodes retained attempts and reuses
  `accounting.reconcile` for scored/expired observations. It must reject changed
  original deadlines across **all** attempts, including invalid results. It never
  rewrites an earlier result to match a later replay.
- STORE-5: Summary fields are `state`, `first_score_at_ns`, `on_time`,
  `duplicate_scores`, `expired_attempts`, `invalid_attempts`, `deliveries`. Invalid
  attempts are separate from successful predictions; invalid-only state is
  `invalid`, no deliveries is `pending`. A previously on-time score remains
  scored/on-time when an expiry arrives later. Conflicting score probabilities
  raise on summary, but all raw conflicting records remain retained.
- STORE-6: `count()` reports durable delivery-row count. Closing and reopening
  preserves observations/counts and the first-score time. The store retains only
  prediction metadata/probabilities, not request features or click labels.

Tests use temporary local databases, reopen them, and verify real SQLite rows,
original timing, duplicate/conflict behaviour and domain reconciliation.
Per-record FULL-sync transactions deliberately prioritise this correctness
contract. Any later batched persistence benchmark must label its durability and
completion boundary separately from Kafka-output throughput.
