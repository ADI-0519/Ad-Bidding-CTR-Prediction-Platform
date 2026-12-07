# Clock diagnostic: sampled evidence, not a stability certificate

`clock-doctor` samples one process's epoch and monotonic interval clocks, using
`time.perf_counter_ns` for intervals as the benchmark does. It uses no model
or Kafka client and changes no CPU mask, host clock, worker, deadline, queue or
pacing policy. The CLI's model-free import path is tested separately. It is a
standalone preflight tool, not automatic benchmark-gate integration.

## Run

From the locked environment, choose a **new output file**:

```shell
uv run --no-sync ctr-platform clock-doctor --output artifacts/clock-source-001.json --duration-seconds 120 --sample-rate 500 --max-samples 100000 --max-events 64
```

Inside the existing [Linux reference environment](LINUX_REFERENCE.md), caller
tooling may pin a permitted mask before Python starts:

```shell
taskset --cpu-list 8,10,12,14 /opt/venv/bin/python -m ctr_platform clock-doctor --output /output/clock-source-001.json
taskset --cpu-list 0,2,4,6 /opt/venv/bin/python -m ctr_platform clock-doctor --output /output/clock-worker-001.json
```

These are separate invocations, not a distributed clock-synchronisation test.
Masks must already be available to the caller; the diagnostic never widens them.
An existing output is refused before sampling. Retain every result, including
failures; missing output is not evidence that a clock was healthy.

| Control | Default and bound |
|---|---|
| `--duration-seconds` | 120; positive, at most 600, whole nanoseconds |
| `--sample-rate` | 500 Hz; integer 1–10,000 |
| `--max-samples` | 100,000; integer 1–1,000,000; requested duration/rate must fit |
| `--max-events` | 64 saved anomaly samples; integer 1–1,024 |
| `--offset-drop-threshold-ns` | 100,000; integer 0–1,000,000,000 |

Sampling iterations, saved evidence and each requested wait are bounded. Actual
cadence/elapsed time can differ under preemption or faulty clocks; inspect actual
sample count, duration, completion and stop reason. This is not a throughput or
real-time scheduling benchmark.

## Interpret

| Status | Meaning | CLI exit |
|---|---|---:|
| `anomalies_observed` | At least one sampled epoch/monotonic reversal or bracket-separated offset drop; remains positive evidence if sampling is incomplete | 1 |
| `no_anomalies_observed` | Sampling completed without detecting those anomalies during this observation | 0 |
| `incomplete` | Requested duration was not covered; never a healthy result | 1 |
| `failed` | Invalid clock read, sleep failure or changed diagnostic source; inspect the retained error | 1 |

Invalid arguments, configuration or destination errors exit 2. Exit 0 is **not**
a claim of future clock stability: `clock_stability_certified` is always false.
A positive result warrants environment diagnosis, not clamping timestamps,
relaxing order checks or resetting TTLs. A negative result alone cannot qualify
a serving run; its independent source/accounting/SLO controls still apply.

Each sample reads interval-before, epoch-first, epoch-last, interval-after.
Direct reversals include intra-sample order and current-before versus previous-
after order. Valid brackets provide a conservative epoch-minus-monotonic interval;
both bounds are expanded by `resolution_padding_ns`, the ceiling of the sum of
the two default clocks' advertised resolutions in nanoseconds. An offset-drop
event requires separation beyond this padding/read-bracket uncertainty and the
declared threshold. Invalid brackets produce direct evidence but no offset
conclusion. This is conservative quantization padding, not a calibrated complete
error budget. Direct backward epoch/interval readings remain anomalies regardless
of that padding; smaller offset changes may be unresolvable.

On CPython 3.12 Windows, `time.monotonic_ns` uses coarse `GetTickCount64`, unlike
the benchmark's `QueryPerformanceCounter` interval clock. The retained first
Windows diagnostic reported offset-only flags from that mismatch/quantization,
not demonstrated wall-clock reversals. It remains a diagnostic measurement bug.
Metadata now explicitly names the actual interval clock and records both clocks'
resolutions. Exact injected test readers use zero padding and are labelled as
injected, not builtin-clock observations.

`anomaly_samples` counts the **union** of anomalous samples. Category counts can
overlap and must not be summed as distinct events. Saved-event truncation is
`events_omitted = anomaly_samples - events_saved`; counters continue after the
saved-event cap. First/last samples and bounded anomalous examples are retained,
not every sampled point. The historical raw probe's overlapping-category flag is
preserved unchanged; this tool does not rewrite it.

Timestamps/deltas are exact JSON integers, not strings or floating-point epochs.
Consumers must parse integers beyond 2^53 exactly. Runtime metadata records PID,
available affinity, clock implementations, kernel/clocksource/boot/time namespace
where readable, injected-reader flag and source/writer hashes. Unknown fields are
null, not inferred. This identifies the observed process/environment, not the
responsible WSL, host synchronisation or hardware component. Injected test-reader
reports are not observations of the builtin clocks.

Implementation and deterministic acceptance are specified in
[Spec 041](specs/041-clock-coherence-preflight.md). Sources:
[Python clock semantics](https://docs.python.org/3.12/library/time.html),
[Linux clock domains](https://man7.org/linux/man-pages/man2/clock_gettime.2.html).
