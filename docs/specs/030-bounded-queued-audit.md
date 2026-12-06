# Spec 030: bounded off-pacing audit writes

Status: implemented and locally accepted after spec-first/red-green validation. Focused capture/benchmark tests and a supervised real-Kafka functional smoke passed. Final full-suite validation and the prospective timed queued diagnostic remain separate gates. Historical split/shared arms remain unchanged.

## Evidence and question

The completed split arm emitted all 300,000 measured jobs and observed all within deadline, but source fidelity failed: lateness p99 11.3461 ms and peak 10 ms bucket 90 >51. Its source lock-acquisition maximum was 0.1731 ms and formatting maximum 0.2431 ms. Some measured buffered-write spans were 21.9626 ms and 19.3168 ms; the larger 75.8666/43.36 ms extremes were warm-up, not measured-phase attribution. These spans include I/O, scheduling and GIL effects; they do not isolate filesystem service time.

The original decision rule required finishing the matched shared arm first. Both arms completed with all 300,000 measured jobs sent and timely, but both failed arrival fidelity; their [retained comparison](../results/audit-writer-comparison.json) is not a capacity pass. The approved next diagnostic compares the split file layout against a queued writer using the same two spools and post-drain merger. The treatment moves writes off the pacing/collector threads; it does not alter the model, worker logic, clock, schedule, sleep, phase boundary, TTL or fidelity thresholds.

## Implemented bounds and API

- Add `queued` to the single-source mode tuple/validator, preserving `shared` as default.
- Extend `AuditTrace` with defaults `max_pending_bytes=8_388_608`, `max_pending_records=8_192`, `max_frame_bytes=2_097_152`, `drain_timeout_s=10`.
- Pending byte and record limits include the frame currently being written, not just deque contents. Reserve both atomically. Release only after a complete successful write.
- Frame bytes are created on the originating thread using the existing canonical serializer, once. The queue stores immutable bytes, role, kind and enqueue timestamp. The cap bounds accepted serialized payloads; two foreground temporary frames and bounded Python container overhead are additional, explicitly reported memory.
- Capacity/frame overflow is fail-fast: never wait for capacity, silently drop a record or declare partial capture valid. A short condition/mutex can incur scheduling delay; this is not a hard real-time lock-free guarantee. Never hold that condition during file I/O.

## Ownership and state machine

`NEW -> OPEN -> DRAINING -> CLOSED`, with sticky `FAILED`/fatal-cleanup flags.

One daemon writer actor owns both role spools and their closure. Foreground roles retain their one-thread ownership and common serialization/probes. A single bounded deque/condition carries frames. The actor pops under the condition, releases it before writing, then accounts for completion. It must not mutate timing/identity fields or recompute predictions.

Normal shutdown stops producers first, rejects new capture, drains accepted frames for at most 10 s, joins the actor, closes its files and runs the existing exclusive source-then-collector merger. Complete capture requires accepted==written, pending==0, rejected==0, no worker/capture errors, successful close and matching byte totals. Merge/copy costs remain untimed and explicit.

Capture entry is single-attempt: a failed startup object cannot launch a second actor even when metadata could not be written. An audit-startup failure also closes the benchmark's unstarted Kafka consumer before source publication; fatal error identity is preserved.

On ordinary overflow or write failure, preserve the partial spools, counters and first error. A stopped/drained actor may leave an invalid failed study case; later cases may continue only when cleanup actually completed. A collector-thread-caught error remains sticky at context exit.

On drain/startup timeout with a live actor, do not close its active stream from another thread and do not claim cancellation of an OS write. Raise `FatalAuditCleanupError(BaseException)`. The experiment must clean up its Kafka workers and affinity, rethrow, and the study must abort/incomplete rather than continue with a live audit actor. The source-harness process must exit after this fatal condition. Tests may unblock a deliberately stalled fake writer solely to reap their fixture thread.

## Metrics

Retain bounded per-role acquisition/format/write probes. In queued mode foreground enqueue and background write are distinct spans. Report accepted/written/rejected/pending records and bytes, peak occupancy, oldest pending age/max residence, actor startup/drain status and first failure. Store at most eight largest intervals per stage, not an unbounded event list. Serialization and bookkeeping still use the shared CPython process/GIL; this intervention does not promise to eliminate all source jitter.

## Predeclared comparison

New frozen source version, same 120 s warm-up /120 s measurement /15 s result drain, 2,500/s, same four workers, bundle, CPU masks, broker quota and strict arrival/SLO gates. Compare split against queued, retain both outcomes and structural audits. Queue persistence must complete before any capture-valid statement. No concurrent timer/last-slot adjustment. A passing source is a workload-control result, not an isolated model-speed gain.

## Acceptance evidence and remaining diagnostic

Deterministic blocked-writer tests verify in-flight accounting, immediate overflow without producer waiting, immutable serialization, exact no-loss drain and bounded top histories. Injected write failure and caught caller error both invalidate capture. A live writer beyond the drain deadline raises the fatal type, leaves stream ownership intact and prevents the next study case. Startup-failure tests verify consumer cleanup and refusal to launch a second actor on the same failed object. The real-Kafka smoke uses a generous correctness-only deadline and is not a load/SLO test; the declared timed workload keeps its 250 ms deadline.

The timed diagnostic must still pass the unchanged source-fidelity, delivery, monitoring and SLO gates, followed by an independent trace recount. Unit tests and a functional smoke do not establish a performance improvement.
