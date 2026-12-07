# Instrumented diagnostic: service passed, source control failed

The [predeclared diagnostic](../../configs/kafka-diagnostic-study.json) ran after
code freeze `f1ac539`: 120 s warm-up, 120 s measurement, 15 s drain, 2,500 intended
events/s, four workers, maximum consume size 64, vector scoring and the unchanged
250 ms TTL. The same 25-tree bundle/data and logical CPU masks were retained.
This is a shared Windows host with a Docker Desktop RF1 broker, not exclusive
cores or an idle-host claim.

## Verdicts must remain separate

| Check | Result |
|---|---|
| Intended / sent / input ACKs | 300,000 / 299,999 / 299,999 |
| Valid scored / timely / expired | 299,999 / 299,999 / 0 |
| Unknown ACKs / unresolved ACKs / duplicate scores | 0 / 0 / 0 |
| Scored-result p50 / p95 / p99 | 11.2455 / 45.1409 / 62.9892 ms |
| Timely completions inside measurement window | 299,971 (2,499.7583/s) |
| Sent-cohort deadline success | 100% |
| All-intended timely fulfillment | 99.9996667% |
| Source lateness p99 | **13.0135 ms**, fails ≤10 ms |
| Maximum starts in a fixed 10 ms / 100 ms bucket | **155 / 329**, fails caps 51 / 314 |
| Fresh complete lag samples / monitor errors | 264 / 0, across whole supervised lifecycle |
| Worker diagnostic structural checks / normal exits | 4 / 4 passed |
| Source tree unchanged | Yes |
| Overall control-valid capacity evidence | **No** |

All 299,999 acknowledged measured inputs reconcile exactly. The independent Node
recount matched 1,799,998 trace lines, including 600,000 warm-up/measured source
identities. The historical v2 `delivery_accounting_valid` flag is nevertheless
false because its definition also included zero unsent starts. This source
shortfall is preserved; a prospective semantic correction separates accepted-job
reconciliation from arrival fidelity without relaxing the composite gate.

The sole unsent event was the final intended occurrence, scheduled 0.4 ms before
the measurement boundary. Its predecessor was sent at 119.9995227 s; a collector
observation at 120.0000604 s preceded the unsent log. This small boundary miss is
separate from the source's larger intermittent 50–63 ms gaps and catch-up bursts.
Keeping the source average near 2,500/s does not make those bursts faithful arrivals.

## Measured worker stages

The [machine-readable worker analysis](worker-diagnostic-v2.json) selects **41,275
whole batches**, with consume start and commit end both inside measurement.
It includes 299,967 rows and excludes four boundary batches; it is not the same
population as the measured-source cohort above. Realized consume size averaged
**7.27** (median 7, p99 32), not the configured maximum 64.

| Per-consumed-batch span | Median | p99 |
|---|---:|---:|
| Consume call | 6.0586 ms | 15.5411 ms |
| Shared feature transform | 0.5606 ms | 2.6532 ms |
| Model-call wrapper | 0.2279 ms | 1.4315 ms |
| Result encoding aggregate | 0.0765 ms | 0.3181 ms |
| Producer flush | 1.7172 ms | 34.6357 ms |
| Synchronous commit | 0.9373 ms | 1.9926 ms |

These are unweighted batch distributions, not per-request native inference
quantiles. **Do not add their percentiles.** Post-commit to next nonempty consume
had median 0.0663 ms and p99 0.2051 ms, including diagnostic flush, other intake
work and possible empty consumes; it is not pure diagnostic I/O overhead.

Native callbacks supplied 119 producer and 119 consumer frames per worker inside
the measurement bounds (952 total). No in-window increase in sampled request
timeouts, transport errors/retries or disconnect counters was observed. Producer
message queue p99 was 8, maximum 24; consumer fetch queue p99 was 21, maximum 27.
Native RTT window maxima approached 54–56 ms. Callback-filtered snapshots can
straddle boundaries and are not pooled request latency distributions.

Reproduce the worker analysis with a new destination:

```shell
node scripts/analyze-worker-diagnostics.mjs --experiment artifacts/kafka-instrumented-diagnostic-v2/runs/instrumented-worker4/repeat-00 --output artifacts/worker-diagnostic-v2-analysis-reproduced.json
```

The [analysis CLI](../../scripts/analyze-worker-diagnostics.mjs) validates safe
forward timing, resolves archived local telemetry paths and refuses overwrite.
Its five acceptance tests include malformed clocks and empty cohorts.

## Next experiment, not an inferred cause

The trace lacks source log-lock/format/write spans, so it cannot prove the
shared audit writer caused source pauses. Source CPU averaged about 0.622 core
equivalents, not sustained saturation. Whole-host sampled CPU averaged 30.45%;
source-mask CPUs averaged 25.53%, worker-mask CPUs 42.29%. These observations
neither certify idle resources nor establish a competing-load explanation.

The [matched writer experiment](../../configs/kafka-audit-writer-study.json)
compares shared versus role-owned writers **inside the same process**, with
identical span instrumentation in both arms. It holds clocks, GIL, source pacing,
model, workers, deadlines and durability fixed. Merging split traces happens
after drain, and original source/collector observation times remain authoritative.
This is a hypothesis test, not a declaration that splitting writers solves the
source. No longer reference run or causal scaling study qualifies until source
fidelity and service gates pass together. The old failed soak remains unchanged;
the improved service numbers above are **not** a controlled speedup estimate.
