# Spec 008: Kafka score jobs, results and poison-record audit

Status: transport contract; does not itself establish Kafka processing semantics.

## Exact JSON contracts

Job fields (no extras): `schema_version=1`, `run_id`, `event_id`, `bundle_id`,
`emitted_at_ns`, `ttl_ns`, `features`. The wire `bundle_id` maps to the existing
`ScoreIdentity.bundle_version`. Retry attempts retain identity and original
deadline. No label, target, source outcome or historical clearing price appears
in a job. Feature eligibility reuses the canonical-data validator; model-schema
compatibility is the worker's additional responsibility.

Result fields: the same version/identity/deadline metadata, `status`, `probability`,
`reason`, `source`, `timings`. Source contains exactly `topic`, `partition`,
`offset`. Timings contains exactly `received_at_ns`, `completed_at_ns`,
`scoring_ns`, `batch_size`. `scoring_ns` is elapsed transform-plus-inference time
for the shared scoring batch, **not** a per-record native-inference measurement;
`batch_size` supplies its denominator. Do not sum this shared batch duration over
all its result rows to estimate total worker CPU time.

`scored` requires finite probability in [0,1] and no reason. `expired` requires no
probability, a reason, and completion no earlier than the original deadline.
`invalid` requires a reason and no probability; it is a trusted-ID terminal
disposition, not a completed prediction. Unparseable/untrusted input uses DLQ
instead. Result identity/deadline are never reset to worker admission time.

All original emission, worker wall timestamps and collector observation times
must use a caller-established common clock domain (the initial deployment uses
Unix epoch nanoseconds on one host). Local elapsed scoring duration uses a
monotonic clock. Cross-host latency evidence additionally requires measured clock
skew; serializing nanoseconds alone does not provide clock synchronization.

## Requirements and public API

- WIRE-1: `ScoreJob(identity,deadline,features)` stores validated immutable feature
  values; `.to_bytes()`/`encode_job` uses shared canonical JSON. `decode_job(bytes,
  expected_bundle_id=...)` checks the pinned immutable model identity before
  returning work. Versions, identities, deadlines and feature eligibility reuse
  existing domain rules.
- WIRE-2: Parsing refuses duplicate keys at any depth, unknown/missing keys,
  non-object envelopes, non-finite values, boolean integers and non-UTF-8 bytes.
  Version is exactly integer 1. Wire bodies are at most 1 MiB; clock values and
  offsets fit nonnegative signed-64-bit integers; TTL and batch size are positive.
- WIRE-3: `SourcePosition(topic,partition,offset)` retains exact Kafka source
  provenance. `ScoreResult(identity,deadline,status,source,received_at_ns,
  completed_at_ns,probability=None,reason=None,scoring_ns=0,batch_size=1)` validates
  result semantics. `encode_result`/`decode_result` round-trip all original
  metadata, source and timing fields. Completion cannot precede receipt/emission.
- WIRE-4: `.to_observation(observed_at_ns)` creates the existing `Observation`
  only for scored/expired results and only using **collector** observation time.
  Invalid results are enumerated separately and cannot become score observations.
  Worker completion is not collector latency or deadline success.
- WIRE-5: `make_dlq(payload,source,reason)` returns a bounded audit record with
  original byte length, SHA256, first at most 4096 bytes base64-encoded, truncation
  flag and source coordinates. Reasons are short nonblank codes, not exception
  traces. No unreliable identity is invented from poison bytes. Kafka tombstones
  may be audited as `payload=None` with a null byte count, distinct from empty
  bytes. DLQ enqueue/commit safety is specified in the worker increment.

Acceptance tests cover valid round-trips, original deadline preservation,
immutable feature copies, strict nested parsing, pinned bundle rejection,
probability/timing/source guards, collector-time semantics and bounded DLQ audit.
