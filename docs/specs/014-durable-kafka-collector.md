# Spec 014: Kafka output collector with durable SQLite acknowledgement order

Status: correctness path, separate from the in-memory benchmark collector. The
per-record SQLite FULL-sync path is not included in Kafka-output goodput claims.

## API and requirements

- COLLECT-1: `collect_batch(messages,consumer,store,clock_ns=...,after_stored=None,
  expected_topic=None) -> int` validates all output source coordinates and
  strictly decodes all results before writing. The optional expected topic is
  supplied by the runner; absent it, the first message determines the topic.
  Empty batches return zero without reading a clock, touching SQL or committing.
- COLLECT-2: Materialise each delivery using `ResultStore.record` with its **output
  Kafka** coordinates and collector epoch timestamp. The worker result's source
  coordinates remain the input request's identity, not the SQL delivery key.
  Every SQL commit must succeed before a synchronous Kafka output-offset commit.
- COLLECT-3: Reuse shared `kafka.message_positions` and `kafka.commit_processed`
  with the worker. They enforce per-partition strictly increasing delivered
  offsets and next-offset commits, check Kafka errors, and validate complete
  synchronous commit results. There is no second offset policy in the collector.
- COLLECT-4: Malformed result JSON, source errors, SQL failures, the
  `after_stored` hook raising, or commit failures stop the caller; do not skip or
  commit past the failed batch. Some earlier SQL records can already be durable.
  Replaying them is idempotent and preserves the original observation time.
  Poison output remains in Kafka for diagnosis rather than being silently
  discarded or assigned a fabricated score identity.
- COLLECT-5: `run_collector(database,bootstrap_servers,group_id,output_topic,
  max_records=None,ready_file=None,stop_file=None,
  after_stored_before_commit=None) -> int` uses manual commit/offset storage,
  bounded batches of at most 64, and a 100 ms idle poll. `max_records` counts
  processed deliveries, including already-stored replays, not newly inserted SQL
  rows. Cap the final batch at the remaining count.
- COLLECT-6: Signal readiness only after actual partition assignment, never by
  consuming and discarding a first result. Refuse stale readiness/stop markers.
  A stop marker exits after any current batch completes safely; while idle it is
  checked each 100 ms poll. Always close the consumer and SQL connection on exit.
  A finite record count does not invent missing input; without enough assigned
  data the runner waits until the stop marker or interruption.

The test hook runs once after the batch's SQL records have committed and before
the Kafka offset commit. It supports a real collector-crash/replay experiment.
There is still **no atomic transaction across Kafka and SQLite**. This is durable
idempotent materialisation under at-least-once output delivery.

Tests use real SQLite and scripted consumers for operation ordering/replay, plus
runner assignment/readiness/count/stop/resource cleanup. Real broker validation
is a separate integration test.
