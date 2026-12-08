# Spec 056: bounded fault-time audit-writer stack evidence

Status: implemented after observed spec-first/red-green validation and clear
independent review; root's wider validation remains a separate gate.

## Observed evidence gap

The separately declared runtime-isolation pilot v5 exhausted the existing
8,192-record audit queue and then exceeded the unchanged ten-second writer join
bound. Its saved metadata reports one source frame after queue-wait observation
but before successful write accounting. Later spool byte counts are consistent
with writer progress after that failure snapshot. Neither the saved probes nor
these later bytes distinguish a buffered write, accounting wait or descheduling;
they do not establish deadlock, filesystem service time or a GIL cause.

The diagnostic adds evidence at an already-fatal timeout. It does not repair
capture throughput or establish readiness for another pilot. Preserve all earlier raw files.

## Contract

- Only on an audit-writer startup/join timeout, obtain a best-effort Python stack
  for the exact owned writer thread using `sys._current_frames()` and its Python
  thread identifier. Do not retain other threads' frames or any live frame in
  capture state.
- Retain at most sixteen frames, innermost first. Each contains only bounded
  filename (1,024 characters), function name (256 characters) and line number;
  never extract locals, source lines, payloads or exception messages. Record
  truncation, the writer's Python/native identifiers, an observation monotonic
  timestamp and the timeout phase. An absent frame or snapshot failure has an
  explicit unavailable/missing status; failure metadata contains exception type
  only, not a potentially sensitive message.
- Add this non-authoritative diagnostic to summary/metadata only after timeout.
  It is a non-atomic observation, not proof of a deadlock or a complete native
  stack. It is never used by a capture/evidence acceptance predicate.
  Bounded content does not guarantee publication time: existing summary/metadata
  code still acquires capture locks, which could themselves be stuck.
- No per-record stage updates, profiling, queue resizing, new scheduling/yield,
  I/O retry, changed drain/startup bound, stream-ownership change or successful
  path stack lookup is permitted.
- Diagnostic acquisition is best effort and must not replace an established
  `FatalAuditCleanupError` or an existing fatal/interrupt primary. Prepare that
  fatal primary before fallible fault-time diagnostics/reporting. Missing frames,
  ordinary errors and diagnostic interrupts cannot make the case recoverable or
  replace the original fatal identity. Existing fatal exception precedence and
  actor-owned closure remain intact.

## Required acceptance

Use tiny event-controlled fixtures and shortened existing test drain bounds, no
real broker, load, profiler or operating-system stall:

1. A blocked writer's snapshot identifies its exact thread and includes the
   fixture write plus production persistence/writer frames. Only the permitted
   frame fields are present, with at most sixteen entries, and metadata remains
   fatal/incomplete. The foreground must not close the live stream.
2. A fixture blocked after persistence but before queue confirmation yields a
   different, accounting-wrapper stack, without an active write frame; confirmed
   role records and pending queue conservation retain their existing meaning.
3. A blocked startup records a startup snapshot without waiting ten seconds in
   the test, using an event-controlled readiness result. The actual configured
   production startup bound remains unchanged.
4. Missing writer frames, ordinary snapshot errors and snapshot interrupts
   preserve fatal cleanup. An existing fatal/interrupt primary is preserved by
   identity. Diagnostic metadata never stores the error message or payload.
5. A synthetic stack longer than sixteen frames demonstrates truncation and
   filename/function bounds without exposing frame objects in the report.
6. Healthy capture and ordinary recoverable capture failure perform no stack
   lookup and have no timeout-diagnostic field. Existing capture, queue, fatal
   cleanup and exception-precedence tests remain green.

Test fixtures may release their blocked writer after asserting fatal behavior
solely to reap the test actor. Production still requires source-process exit
after an unjoinable writer; a later diagnostic must not upgrade failed evidence.

## Local validation evidence

The new deterministic fixtures first returned nine failures and two passes
(expanded subtests), with 24 existing tests deselected. They demonstrated both
absent timeout-stack evidence and a reporting interrupt replacing the writer
timeout fatal exception. After implementation, the complete focused trace suite
passed 32 tests and 36 subtests in 0.50 seconds. Ruff check/format and whitespace
checks passed. No broker, load, profiler or workload retry was run for this
diagnostic increment.

An independent read-only reviewer found no blocker and reran the same complete
focused suite: 32 tests and 36 subtests passed. The reviewer explicitly retained
the existing lock-dependent metadata-publication limitation above.
