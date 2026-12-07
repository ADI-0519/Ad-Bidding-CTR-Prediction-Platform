# Spec 044: opt-in component capture-call wall/CPU attribution

Status: implemented after observed missing-helper and concurrent-error-cap red
phases. Root's final helper/component check passed 36 tests; the complete suite
passed 482 tests plus 697 subtests, including actual Kafka, at 90.87% combined
coverage. Ruff passed all 67 Python files. Independent review found no blocker.
Timed component/full-pipeline conclusions remain separate evidence. Specification
and deterministic acceptance tests preceded implementation.

This is a diagnostic of the existing capture component, not another writer,
model benchmark or explanation of every pipeline stall. Thread CPU excludes
sleep/wait time but cannot alone distinguish GIL contention, blocking I/O, an OS
ready-queue delay, ancestor-job throttling or other waits. Current-job queries do
not establish the absence of ancestor constraints or an idle host.

## Narrow opt-in

`run_capture_benchmark(...,capture_cpu_spans=False)` keeps the exact existing
`_MeasuredTrace` class/method path when off: no write wrapper or additional
per-call timer reads. Enabled mode selects a small private subclass that shares
the existing actor instrumentation and delegates each actual `super().write`
once through a bounded helper. No production `AuditTrace`, Kafka, worker, clock,
pacer, queue, buffer or priority policy is changed. Root owns the CLI flag.

- CPU-1: In the caller's thread, obtain native TID and bracket the actual
  super-write with `perf_counter_ns` and `thread_time_ns`: wall-start, CPU-start,
  body once, CPU-end, wall-end. Store actual endpoints, not independently selected
  CPU/wall tails. Whole-call scope includes existing locks, formatting, writes and
  bookkeeping, plus imperfectly simultaneous timer acquisition; it is not stage
  CPU, disk latency or pure off-CPU time. Queued calls measure foreground admission,
  not background persistence; existing actor lifecycle CPU stays separate.
- CPU-2: Each role records attempted/body/timed/failed-call counts, cumulative wall
  and CPU nanoseconds, CPU-greater-than-wall count, native TID and wall-ranked
  matched top eight calls. Failed bodies with valid timers remain timed samples;
  never infer admitted frames from attribution counts. One timed invocation is
  one sample even when failure and CPU>wall flags overlap. Saved/omitted/truncated
  counts use timed-call union, not category sums. Keep bounded errors and state.
  Only the shared error path uses a lock for count/capped-message consistency;
  error formatting happens outside that lock. Normal timed calls add no such lock.
- CPU-3: CPU>wall can arise from accounting granularity and asynchronous reads;
  preserve it without clamping. Include the same builtin thread-CPU backend/info
  used by whole-block CPU, PID, native role IDs and injected-timer indicator.
  Nanosecond units are not a promise of nanosecond accounting accuracy. Native
  TIDs identify application-role lifetimes, not OS Ready state or future TID reuse.
- CPU-4: Strict integer/nonnegative endpoints and nondecreasing CPU/wall timers
  are required. Instrumentation errors invalidate attribution. If the body
  succeeded, propagate a timer failure. If it already raised any `BaseException`,
  preserve that same exception and attach diagnostic context rather than masking
  it. Initial instrumentation failure may prevent body invocation; report it as
  such, never as a successful capture. Role ownership remains one writer per role.
- CPU-5: Enabled mode is explicitly instrumented diagnostic evidence and always
  sets `service_rate_evidence_valid=false`, even if arrival/conservation controls
  pass. Additional per-call clock/probe work has overhead. Its capture validity
  also requires valid instrumentation. Disabled reports explicitly have no such
  attribution rather than invented zeros. Comparisons must name the mode.

Acceptance uses injectable deterministic timers/native IDs, wall/CPU mismatch,
overlapping flags, bounded matched top-eight retention, failed-body accounting,
backward/invalid clocks, original `BaseException` preservation and exactly one
super-write invocation. Tiny real-file component tests check mode/config/report
integration and diagnostic-only eligibility, not performance targets. Public timed
diagnostics follow source freeze; no GIL/disk/host cause is asserted beforehand.

Sources: [Python thread CPU clocks](https://docs.python.org/3.12/library/time.html#time.thread_time),
[native thread identifiers](https://docs.python.org/3.12/library/threading.html#threading.get_native_id),
[Windows thread timing](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getthreadtimes).
