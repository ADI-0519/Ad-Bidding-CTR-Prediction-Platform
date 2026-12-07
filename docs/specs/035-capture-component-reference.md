# Spec 035: bounded audit-capture component reference

Status: implemented after observed red/green validation. Root's final focused
check passed 39 methods plus eight subtests, including CLI flow, selected-role
profile scope, partial-merge recovery and failure cleanup; Ruff passed on all
62 Python files. Full-suite and timed-matrix evidence remain separate checks.
This is a component experiment, not model-serving, Kafka or bidding-capacity evidence.

## Fixed workload and reuse

`run_capture_benchmark(templates_path, output_dir, *, rate=2500,
warmup_seconds=5, measure_seconds=30, audit_writer_mode="shared",
audit_buffer_bytes=8192, max_records=1000000, profile=False,
profile_role="source")` exercises the real
`AuditTrace` and real exclusive binary files in all three existing modes. Do not
replace its serializer, writer, queue, buffer policy or merge implementation.
Queue limits remain 8 MiB/8,192 physical records including in-flight, 2 MiB per
frame, with the existing ten-second drain. No model or Kafka client is started.

The strict, finite JSON fixture contains exactly `source`, `input_ack`, `result`
payload objects, with neither `kind` nor `_capture` reserved keys. Bound the
fixture to 64 KiB. Preserve its metadata/payload widths and record its raw hash;
it is not a source of actual acknowledgements or new predictions.

Two paced threads share one `perf_counter_ns` origin and half-open phase windows.
The source thread alternates source/ACK frames uniformly at **2 × logical rate**;
the collector writes result frames at logical rate. These independent schedules
are an idealized frame-service workload, not causal Kafka ordering. Each frame
adds `_capture` metadata: role, role-local index, phase, scheduled and actual
start timestamps. Per-role order is strict; cross-role file order is irrelevant.
The total intended **physical** frames are three times the logical occurrences
in warm-up and measurement; reject totals above the caller cap or one million
before creating an output generation. Each phase must contain a whole logical
number of occurrences, checked with exact decimal-rational arithmetic; total
configured warm-up plus measurement is bounded to 600 seconds. Never renormalize
after failure.

## Evidence and lifecycle

- Track every planned frame as admitted, failed, or unsent, preserving partial
  logical triples. Report measured per-role arrival controls through the shared
  arrival helper, at physical rates 2r/r; failed attempts remain failures.
- Recount closed files independently using role/index identities, kind/order/
  phase/timestamp checks, duplicate detection and hashes. On capture failure use
  both preserved role spools when available, even if a failed merge left a partial
  observations file. `recount_capture(...,merged_complete=None)` retains the raw
  fixture/standalone preference for an available combined file; the runner passes
  the actual capture-complete flag explicitly. Record selected input paths/policy.
  Compare the exact admitted
  identity bitmaps, not counts alone. Bound raw lines and parser state.
- Record `thread_time_ns` for both paced threads and process CPU. A benchmark-only
  subclass wraps `super()._run_writer()` exactly once with two thread-CPU clock
  reads, measuring the actual queued actor without another writer implementation.
  Source/collector and actor CPU are distinct; never call a CPU residual writer CPU.
- Reuse production source/runtime snapshot helpers. Retain fixture/config/source/
  hardware fingerprints, audit probes, physical counts, phase limits and errors.
  All per-frame state is explicitly bounded O(intended physical frames).
- `profile=True` selects exactly one role per diagnostic generation using
  `profile_role` (`source`, `collector`, or queued-only `actor`). Use the standard
  library's pure-Python `profile.Profile(timer=time.thread_time,bias=0.0)` and
  preserve explicit backend/role/CPU-timer/bias metadata. Its substantially higher
  overhead makes every profiled run ineligible for service-rate evidence.
  Actual CPython 3.12 tests found that concurrent cProfile instances conflict and
  a single instance observes other threads through global monitoring events;
  those failed diagnostics remain recorded. The thread-local selected profile
  must include actual actor work only when actor is selected. No cProfile result
  is mislabeled as thread-local. Profiling does not replace independent CPU clocks.
- Stop both paced threads on first ordinary capture failure. Join them before
  closing capture, then retain a failed summary and exact recount. If a paced
  thread or I/O actor cannot join, preserve `FatalAuditCleanupError`; do not close
  an active stream or claim OS writes can be cancelled. The caller process must
  exit. Ordinary failure may return invalid evidence only after threads stop.

`capture_valid` means all admitted frames match the closed-file recount and
capture sealed without error; it is separate from zero-unsent arrival fidelity.
`service_rate_evidence_valid` additionally requires both physical arrival gates,
all intended frames admitted, and profiling disabled. No SLO for CTR results,
broker durability, filesystem-only latency or hard real-time scheduling follows.
This field means **capture-admission-rate evidence with eventual closed-file
conservation**, not writer-persistence throughput inside the measured window.
Retain the before-close queue/probe snapshot and actual close/drain timestamps;
an admitted queued frame can finish after its scheduled phase. Finite-run queue
bounds and eventual drain do not by themselves establish stable service capacity.

Acceptance uses tiny real-file workloads, independent malformed/reordered trace
fixtures, controlled writer failures, preflight bounds, and actual profile files.
It checks conservation and safe shutdown, not a performance target. Root runs
the predeclared component matrix separately after source freeze.

References: [Python thread-specific profile hook](https://docs.python.org/3.12/library/sys.html#sys.setprofile),
[pure-Python profiler](https://docs.python.org/3.12/library/profile.html),
[CPython 3.12.7 cProfile implementation](https://github.com/python/cpython/blob/v3.12.7/Modules/_lsprof.c).
