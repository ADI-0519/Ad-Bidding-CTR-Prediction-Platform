# Spec 041: bounded, reusable clock-coherence diagnostic

Status: implemented after the recorded missing-module red phase. Root executed
27 initial focused pytest cases successfully; a fresh-process CLI check also passed
without model-library imports. Actual probes and full-suite evidence remain
separate. The specification and deterministic acceptance tests came first.
After the advertised-resolution correction below, all 35 focused pytest cases
passed, including its eight preimplementation regression failures.

The failed Linux pilot and retained prospective probe positively observed epoch
regressions with forward monotonic readings. The raw probe's truncation flag
double-counted overlapping anomaly categories. Preserve those original artifacts;
this increment is a new diagnostic, not a retrospective correction or host fix.

## Scope and interface

`run_clock_diagnostic(output, *, duration_seconds=120, sample_rate=500,
max_samples=100000, max_events=64, offset_drop_threshold_ns=100000,
epoch_ns=time.time_ns, monotonic_ns=time.perf_counter_ns, sleep=time.sleep)` runs in
one existing process. The CLI command is `clock-doctor`; existing taskset/tooling
may pin that process. No Docker orchestrator, model, Kafka client, host-time or
CPU-affinity mutation, worker/deadline/pacer change, or automatic benchmark-gate
integration is introduced. Module imports use only stdlib and shared artifacts.

- CLOCK-1: Reject booleans/nonfinite/invalid configuration before creating output
  or sampling. Duration is positive and at most 600 seconds, sample rate is an
  integer within 1–10,000 Hz, sample cap within 1–1,000,000, saved-event cap within
  1–1,024, threshold within 0–1,000,000,000 ns. Required nominal samples must fit
  the cap. Refuse an existing output before invoking clocks/sleep. Use the shared
  exclusive JSON artifact writer; do not overwrite earlier evidence.
- CLOCK-2: Every sample reads monotonic-before, epoch-first, epoch-last,
  monotonic-after, in that order. Each raw reading is a builtin nonnegative int64,
  never boolean/float/string. Preserve values as JSON **numbers**, without float
  conversion. Consumers must parse epoch integers exactly beyond 2^53.
- CLOCK-3: A sample has an epoch reversal if epoch-last < epoch-first OR its
  epoch-first < previous epoch-last. Analogous monotonic tests compare after to
  before and current before to previous after. Ordered samples have conservative
  epoch-minus-monotonic interval `[epoch_first - monotonic_after - P,
  epoch_last - monotonic_before + P]`. For default clocks, `P` is the ceiling of
  the sum of epoch/performance-counter advertised resolutions in nanoseconds;
  exact injected-reader helpers default to zero and are labelled as injected.
  `ClockEvidence(resolution_padding_ns=0)` accepts explicit nonnegative int64
  padding without weakening direct reversal detection. Compare previous lower to current upper only
  when both local brackets and cross-sample monotonic order are valid. A gap
  strictly above the declared threshold is offset-drop evidence beyond observed
  read-bracket uncertainty, not an independently calibrated clock-adjustment size.
- CLOCK-4: Per-category counters may overlap. `anomaly_samples` is the UNION,
  incremented once per anomalous sample; retain at most `max_events` unique sample
  events. `events_omitted=anomaly_samples-events_saved`; truncation is true iff
  this difference is positive. Invalid brackets must not produce an offset claim,
  while direct reversal evidence remains visible. Keep only previous/first/last
  samples, counters and the bounded event list, not every sampled point.
- CLOCK-5: Bound sample iterations and each requested wait independently of a
  potentially broken diagnostic clock. Record requested/observed duration,
  nominal/actual sample counts, stop reason and invalid-reader/sleep errors.
  Anomalies remain `anomalies_observed` even if sampling is incomplete; errors or
  insufficient coverage can never yield a healthy result. Sampling cadence is
  not a real-time scheduling guarantee or a service-throughput measurement.
- CLOCK-6: Capture actual available affinity, PID/runtime/kernel, builtin clock
  implementation/resolution, Linux clocksource/boot/time namespace where
  readable, injected-reader flag and source/writer checksums. Unknown metadata
  is null, not inferred. Record facts without changing settings or claiming to
  identify WSL/NTP/hypervisor/clocksource responsibility.

Successful sampling without detected anomalies is named
`no_anomalies_observed`, never “clock stable”. `clock_stability_certified` is
always false. A short negative or missing probe cannot certify future, distributed
or pipeline clock coherence. Preserve failed/partial observations and the original
worker clock-order rejection; no tolerance, clamping or TTL reset is added.

The first Windows execution used coarse CPython 3.12 `GetTickCount64` interval
readings: offset-only flags were caused by resolution mismatch, not direct epoch
reversal. Its raw output is unchanged. The subsequent eight-case red/green
correction selects the benchmark's high-resolution performance counter and adds
both advertised clock resolutions to interval uncertainty. This is not a fully
calibrated uncertainty budget. Prior direct Linux epoch reversals remain evidence.

Acceptance uses exact synthetic readings, large integers, preemption-width
counterexamples, intra/inter-sample reversals, overlapping categories and event
caps. Fake clocks/sleep verify finite runtime/sample handling, immutable output
and error reporting without fragile real-time thresholds. Root owns CLI import/
exit-status acceptance and separately declared actual execution.

Sources: [Python wall and monotonic clocks](https://docs.python.org/3.12/library/time.html),
[Linux clock domains](https://man7.org/linux/man-pages/man2/clock_gettime.2.html).
