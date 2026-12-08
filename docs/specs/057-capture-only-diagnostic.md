# Spec 057: bounded capture-only stall diagnostic

Status: executed once after the prospective plan and runner were sealed and
independently reviewed. It is not a CTR serving qualification,
an unchanged formal-study retry or evidence that the pilot-v5 stall is fixed.

## Question and limits

Can the current queued writer accept the expected three-frame-per-request
capture workload under cooperative pacing when Kafka, model scoring and native
source polling are absent? A failure may now retain Spec 056's fault-time stack.
A pass only concerns this isolated buffered-writer component, not the combined
pipeline, filesystem durability, maximum capacity or a cause of the old failure.

## One declared execution

- New exclusive local generation `artifacts/capture-only-diagnostic-v1`; retain
  the immutable plan, runner and original-input/code hashes before execution.
- Use the real `AuditTrace` serializer and queued writer, original 8 MiB payload
  and 8,192-record capacities, 1 MiB per-stream buffers and ten-second drain bound.
  Do not enlarge queues, retry writes, truncate old spools or alter fatal semantics.
- Load at most 5,000 existing pilot-v5 records from each role and at most 8 MiB
  serialized input in total. Keep source and collector records in separate pools;
  cyclic reuse is explicit. No new Criteo records, labels, model fitting or Kafka.
- One owned producer per role, sharing a synchronized start, on one verified
  source allowance `[8,10,12,14]`. No automatic repin or inherited-budget expansion.
- Sixty seconds at 5,000 source frames/s and 2,500 collector frames/s: planned
  totals 300,000 and 150,000. These are **frames, not predictions or unique IDs**.
  Cooperative millisecond-scale pacing is deliberately not the native source's
  500-microsecond polling-tail workload; pacing lateness must remain visible.
- Observe actual production timing and counts; require original write/queue
  conservation, no rejected frames, bounded actor closure and retained errors.
  Do not infer deadline-success, latency SLOs or independent trace-accounting parity.
- Use deferred merge and close the writer only. Old cyclic payload timestamps
  do not establish sorted full-trace validity; `capture_complete=false` remains
  explicit. Report sealed writer/count conservation separately from full capture.
- Bound producer observation and process execution separately. Failed actor
  closure is not recoverable success. A process creation delay can precede the
  subprocess communication timeout; no strict OS-level deadline is implied.

Do not run another load after a failure to seek a favourable outcome. Preserve
all failed/interrupted generations. Either outcome is diagnostic and must not
retroactively qualify pilot-v5 or replace a planned formal-study cell.

## Recorded outcome

The one declared execution closed without forced cleanup or a timeout. It wrote
all 300,000 source and 150,000 collector frames, **207,328,500 bytes**, with exact
expected per-role file sizes and queue-byte/record conservation. Both producer
completion spans were approximately 60.010 seconds; the supervisor wall span was
60.283 seconds. Maximum batch lateness was 15.982 ms for source and 16.218 ms for
collector, so this is not faithful native constant-rate arrival evidence.

Peak pending work was 125 records / 63,906 bytes; pending and rejected counts
closed at zero. The writer was sealed, not merged: `capture_complete=false` is
retained. Startup/end CPU masks matched; continuous placement was not measured.

This supports buffered-writer feasibility under this isolated cooperative pacing.
It does not reproduce, eliminate or identify the coupled pipeline stall. Any
later native diagnostic needs its own frozen protocol and fresh namespace; no
four-hour confirmation readiness follows. The local plan, raw role spools,
summary, supervision and separate post-close checks remain under
`artifacts/capture-only-diagnostic-v1/`.
