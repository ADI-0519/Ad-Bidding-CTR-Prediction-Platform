# Spec 009: serial vector-batch Kafka worker

Status: specified; real-broker evidence is recorded separately. Date: 2026-12-06.

## Scope and public interface

Implement `WorkerConfig(bootstrap_servers, group_id, input_topic, output_topic, dlq_topic, batch_size=64, batch_wait_ms=5, ack_timeout_s=10)` and `run_worker(bundle_path, config, *, max_records=None, ready_file=None, after_outputs_acked=None)` in `ctr_platform/worker.py`. Expose `process_batch` to test an already-delivered batch against supplied Kafka clients. Parallelism comes from independent worker processes in one conventional consumer group; there is no central dispatcher or per-record process-pool inference.

## Normative requirements

- **BATCH-1:** One batch is in flight. `consume(num_messages=..., timeout=...)` bounds record count and assembly wait; wire payload limits bound per-record bytes. Never accumulate unlimited Python queues. Finite `max_records` caps the requested next batch at remaining work.
- **BATCH-2:** Validate each decoded job using the bundle's shared lightweight `validate_row`, then call `bundle.predict` exactly once for the remaining valid, unexpired rows. Do not independently transform and then transform again inside prediction. One invalid feature row must not discard valid neighbours.
- **DISP-1:** Malformed envelopes, wrong requested bundles and tombstones produce bounded source-addressed DLQ records. Valid envelopes with incompatible model features produce `invalid` results. Expired jobs produce `expired` results without model scoring. Every successful batch produces exactly one disposition per consumed record.
- **DISP-2:** Preserve original identity and deadline. Results use combined `scoring_ns` for shared batch feature transformation plus inference; do not invent a native-only timing breakdown. A job that expires after scoring starts still produces its actual score; collector observation determines timeliness.
- **ACK-1:** Disable auto commits and auto offset stores. Wait for successful delivery callbacks for every output/DLQ record before any input commit. Enqueue success or an empty producer queue alone is insufficient. Apply one bounded acknowledgement budget to the batch, not a per-record flush.
- **ACK-2:** Only after all dispositions are acknowledged, commit explicit next offsets synchronously for each partition's complete delivered prefix. Reject non-increasing delivered offsets within a partition. Gaps in numeric offsets are permitted: Kafka control records, compaction and filtering do not imply missing delivered work. Check per-partition commit errors.
- **FAIL-1:** Output rejection, incomplete/failed callbacks, commit failure or unexpected scorer error stops further intake. Never continue from an uncommitted failed batch without a deliberate replay/seek. No shutdown auto-commit is permitted. Partial publication can create duplicates on replay; this is at-least-once, not exactly-once.
- **FAULT-1:** `after_outputs_acked` runs once per nonempty batch after every output acknowledgement and immediately before the input commit. Exceptions/crashes at this hook cannot advance offsets. It exists for real crash/replay integration, not normal hot-path side effects.
- **LIFE-1:** Load/warm one bundle per worker. Publish readiness only after a consumer assignment, never by consuming and discarding a readiness record. Graceful stop completes the current bounded batch and closes the consumer. Native inference is not forcibly cancellable; a hung native call requires external process supervision.

The acknowledgement budget is shorter than the configured consumer poll interval, but this module cannot guarantee a hard bound on native scoring or eliminate rebalances. A fenced/failed commit is fatal and may cause safe duplicate replay. Kafka replication/acks and idempotent materialization remain separately configured and tested requirements.

## Acceptance cases

Unit acceptance uses scripted clients only to prove ordering and failure rules, never throughput or actual broker durability. Real-broker integration must verify output-before-commit crash replay, fresh assignments, malformed neighbours, expiry, parallel processes and exact input/output ID reconciliation.

1. One vector call for multiple eligible rows, preserving identities and output order.
2. Mixed good/invalid/expired/malformed inputs have distinct dispositions; only good rows reach inference.
3. Producer callbacks complete before commit; safe next offsets are partition-specific, including valid numeric gaps.
4. Failed callbacks, outstanding flush records, enqueue errors and scorer failures never commit.
5. Crash hook runs after acknowledgement but before commit; a hook exception leaves input offsets untouched.
6. Non-increasing delivered offsets fail before producing; per-partition commit errors are not ignored.
7. Invalid configuration, oversized batches and invalid model output fail explicitly.
8. An entirely expired/invalid batch makes no model prediction call.
