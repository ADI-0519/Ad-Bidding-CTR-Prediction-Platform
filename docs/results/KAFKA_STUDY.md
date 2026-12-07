# Kafka CTR serving: implementation and experimental evidence

Date: 2026-12-06. **The implementation and correctness evidence are substantially stronger than the capacity evidence.** All twenty comparison trials and the separate ten-minute run completed. Changed execution conditions, deadline misses and failed monitoring gates prevent treating the results as a clean SLO-compliant capacity or algorithm-effect certificate. The [machine-readable summary](KAFKA_STUDY.json) retains every run and its validity information.

## 1. What was built and verified

The same checksum-verified XGBoost bundle and feature transform serve FastAPI and Kafka. Kafka workers score bounded batches, publish an explicit result or DLQ disposition for each input, wait for output delivery callbacks, then commit the safe next input offsets. Independent worker processes share one consumer group. The optional SQLite collector commits a WAL/FULL audit record before its Kafka output-offset commit.

Real-broker tests cover mixed valid/expired/invalid/poison jobs, output publication failure, output acknowledgement followed by failure before input commit, abrupt worker process exit, expiry on replay after an earlier success, and collector failure after SQL commit. Replay duplicates remain visible as audit attempts; the same output coordinate is materialized idempotently. Earlier observation times survive collector replay.

These are **at-least-once semantics with idempotent materialization**, not a transaction spanning Kafka, HTTP and SQL. The RF=1 development broker does not establish host, disk or availability-zone resilience. See the [streaming guide](../STREAMING.md) and [real-broker acceptance specification](../specs/012-real-kafka-faults.md).

The last full local check of the frozen code passed **218 tests and 380 subtests**, including the opt-in real-broker cases, with **90.19% combined line/branch coverage**. Ruff lint/format checks passed. Remote GitHub CI is configured, not claimed to have run.

## 2. Workload and measurement boundary

- Real feature rows come from the 40,000-record, four-day [Criteo pilot](CRITEO_PILOT.md). This is a convenience sample, not representative production traffic. Repeated workload occurrences are not independent new ML evaluation examples.
- One Kafka job requests one candidate CTR prediction. Click labels are not transmitted. Each occurrence has a unique run/event identity; source-row identity is retained separately.
- Completion means a **unique scored Kafka result observed by the benchmark collector**. Producer acknowledgement is not completion. These rates are neither synchronous HTTP requests/s nor durable SQLite writes/s; SQL is outside the benchmark goodput path.
- Primary latency uses the source/collector process's monotonic clock. Workers retain original epoch emission/TTL; epoch/monotonic drift is recorded separately. Warm-up and drain are not counted as measured-window goodput.
- The goodput population is measured-phase source IDs whose first timely result is observed within the half-open measurement window. This conservatively excludes warm-up spillover and end-of-window drain completions.

The fixed model bundle ID is `1a01e233a28382a8aa4e49c8c23ba67aa4f1a7c96d9a41a95a414d411f4dbc55`; canonical data SHA256 is `9398361a3454c19852515b5c8e605f02bf0c28eeaf026bb5cd0a70ff0a511d6e`.

## 3. Predeclared comparisons

The [repeated-study configuration](../../configs/kafka-repeated-study.json) declares four cases, five repeats each, and block-randomized order with seed 20261206. Each case offers 2,500 jobs/s, with 5 seconds of warm-up, 20 measured seconds, 10 seconds of bounded drain and a 250 ms deadline.

| Case | Kafka consume maximum | Scoring grouping | Worker processes |
|---|---:|---|---:|
| Unbatched transport | 1 | Vectorized (one row) | 1 |
| Batched transport, scalar scoring | 64 | One prediction call per row | 1 |
| Batched transport, vector scoring | 64 | One prediction call per eligible group | 1 |
| Batched transport, parallel vector scoring | 64 | One prediction call per eligible group | 4 |

The singleton/vector control uses the same bundle, configured Kafka batching and acknowledgement/commit logic. Realized batch sizes can still differ because processing speed feeds back into queueing; it is not a perfect isolation of every transport effect.

Workers share logical CPU IDs 0,2,4,6; the source/collector uses 8,10,12,14. These are affinity limits, not exclusive physical-core reservations. The reference host reports a Ryzen 9 9950X3D, 16 physical/32 logical CPUs and approximately 61.6 GiB usable RAM. The separate Docker/WSL broker is limited to two CPUs and 2 GiB memory, with a 1 GiB JVM heap. Its physical CPU placement is not independently reserved.

Broker image: `apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f`. The [compose profile](../../infra/compose.yaml) pins this image and uses named storage. New, namespaced topics and groups are provisioned for each case; only that completed case's exact three-topic namespace is cleaned up after evidence is saved.

## 4. Execution deviations and retained failures

The original schedule completed five runs before a session interruption. One additional attempt stopped before source publication; its files were archived rather than overwritten. The remaining fifteen runs resumed in the original order with unchanged code, model, data, parameters and validity rules. Repeat block 1 therefore spans the interruption and broker restart; these are not twenty uninterrupted trials.

The production-source fingerprint was identical in every completed run: `4980b1de0bbf071d2316bdbc5a4552a0ffca6c17c72215db4cbe83915a4e305c`. The original schedule artifact SHA256 is `8f4f4a93721cd236d5c137c1fcd69afd5315cb6f9630e4c3c64fa03ac50d32a8`.

Foreground workload and high host utilization were observed after resumption. Source send misses, unresolved acknowledged inputs at bounded drain, and resource-monitor RPC timeouts caused affected runs to fail their unchanged gates. These observations identify nonstationary conditions; they do not prove that one particular background workload caused every performance change.

All twenty runs remain in the analysis. Unresolved inputs after bounded drain are **not proof of permanent message loss**. The unbatched baseline could accumulate backlog, and study cleanup intentionally removes its experimental topic after its bounded observation period. Deadline failure, backlog and delivery correctness must not be conflated.

## 5. Repeated-study observations

The following means include **all five available numerical observations**, including audit-invalid runs. They are descriptive, not clean capacity estimates or isolated causal effects.

| Case | Repeats | Audit/control valid | Mean timely predictions/s | Mean of per-run p99 ms |
|---|---:|---:|---:|---:|
| Consume 1, vector, one worker | 5 | 0 | 0.0 | Not available |
| Consume 64, singleton calls, one worker | 5 | 1 | 550.4 | 481.0 (3 available) |
| Consume 64, vector, one worker | 5 | 1 | 1,135.9 | 490.7 (4 available) |
| Consume 64, vector, four workers | 5 | 3 | 1,751.1 | 1,890.4 (5 available) |

The composite validity flag includes source/delivery accounting **and resource-control evidence**. A monitoring timeout is not itself a failed prediction. Ten runs had monitoring errors, nine had unsent intended jobs and nine had unresolved acknowledged jobs at drain; these categories overlap. The report does not collapse them into a generic reliability percentage.

Measured-cohort conservation across all twenty runs:

| Boundary/disposition | Unique jobs |
|---|---:|
| Scheduled | 1,000,000 |
| Not sent before the source phase ended | 34,135 |
| Broker-acknowledged | 965,865 |
| Observed scored output | 427,228 |
| Observed expiry output | 275,222 |
| Unresolved at bounded drain | 263,415 |

Acknowledged jobs reconcile as `427,228 + 275,222 + 263,415 = 965,865`. There were no unknown producer acknowledgements in this study. These are measured-phase totals, not warm-up counts or independent new training/test examples.

An audit-valid run need not meet its SLO. The audited singleton-scoring run completed its accounting but achieved only 87.128% deadline success, with p99 approximately 349.5 ms. In contrast, four audited vector-scoring runs observed all 50,000 measured jobs within deadline:

| Vector configuration | Repeat | In-window goodput/s | Completed-score p99 ms | Deadline success |
|---|---:|---:|---:|---:|
| One worker | 0 | 2,497.8 | 59.7 | 100% |
| Four workers | 0 | 2,494.9 | 64.2 | 100% |
| Four workers | 1 | 2,498.45 | 68.6 | 100% |
| Four workers | 4 | 2,498.95 | 125.2 | 100% |

These are valid **20-second local delivery observations** at a declared load, not peak-capacity estimates or ten-minute validation. At this load ceiling, similar goodput does not establish that more workers improve maximum capacity.

Analysis retains per-run values, unknown/inconsistent controls, invalid pairs and descriptive Student-t intervals. Five paired repeats do not remove host/broker confounding; intervals across the heterogeneous invalid sample are not calibrated uncertainty for a clean algorithm gain. Mean per-run p99 is not a pooled request p99. Quantiles of completed scores also exclude absent results; coverage and miss counts remain essential.

## 6. Measurement defects found before the repeated study

1. **Windows Python redirector:** a preliminary monitor sampled the launcher rather than the actual scoring child. The pilot was excluded from controlled comparisons. Readiness now proves process-tree ownership and bundle identity, pins the actual worker and records both PIDs.
2. **Submillisecond polling:** the installed Kafka client truncates fractional-millisecond poll timeouts. Absolute source pacing now uses Python's high-resolution wait rather than relying on such polls. Scheduling lateness remains recorded; this is not a hard real-time guarantee.
3. **Retained-audit cyclic GC:** a diagnostic generation-2 pause from measurement time 9.9952 to 10.0608 seconds crossed the boundary and explained that run's final missed starts. Other stalls were not explained by GC. The bounded source/collector harness now temporarily suspends automatic cyclic GC during its timed retained-audit context and restores the prior state. Reference counting continues and worker GC is unchanged. This is a load-generator policy, not a model optimization.

Old diagnostics are retained; no validity gate or deadline was relaxed to obtain a headline number. The combined driver change is not reported as an isolated causal effect size for either fix.

A separate instrumented component profile of 4,096 predictions found substantial feature-transformation cost alongside the XGBoost wrapper. Its timings include profiler overhead and wrapper work; they are not pure native C time or end-to-end throughput. This supports keeping preprocessing, inference grouping and Kafka amortization distinct in the interpretation.

## 7. Ten-minute workload

The [predeclared soak](../../configs/kafka-soak-study.json) used four vector workers, a 2,500 jobs/s offer rate, 10 seconds of warm-up, **600 measured seconds**, 15 seconds of drain and the same 250 ms deadline. It ran under observed non-exclusive host conditions, with independent host-load telemetry. No unrelated application was stopped or reprioritized.

| Measured-cohort observation | Result |
|---|---:|
| Scheduled / sent / broker-acknowledged | 1,500,000 / 1,500,000 / 1,500,000 |
| Scored outputs | 1,420,796 |
| Explicit expiry outputs | 79,204 |
| Scored outputs observed late | 37,241 |
| Unique timely scores, including final drain | 1,383,555 |
| Unique timely scores observed inside the window | 1,383,536 |
| In-window deadline-valid goodput | **2,305.89 predictions/s** |
| In-window scored-output rate, including late results | 2,367.96 predictions/s |
| Deadline success / workload fulfillment | **92.237% / 92.237%** |
| Scored-result p50 / p95 / p99 | 14.0054 / 202.8901 / **305.4841 ms** |
| Unsent / unknown acknowledgements / unresolved acknowledged IDs | 0 / 0 / 0 |
| Duplicate outputs / invalid results | 0 / 0 |
| Resource-monitor errors | 12 |

The delivery audit reconciles exactly: `1,420,796 + 79,204 = 1,500,000`. Deadline misses reconcile as `37,241 late scores + 79,204 expiries = 116,445`. Nineteen timely scores arrived after the measurement window; they contribute to cohort success but not window goodput. Quantiles are conditional on scored outputs, **not all requests**, and exclude expiry outcomes.

An independent streaming recount of the full 2.12 GB raw trace reproduced all identity counts, nearest-rank latency quantiles and goodput without using the Python summary implementation. It found no duplicate, unknown or model-mismatched result identities.

The optional [standalone Node auditor](../../scripts/audit-trace.mjs) and [its acceptance contract](../specs/022-independent-trace-audit.md) make that check reproducible. It passed five acceptance tests and the full 4,575,000-line trace check. Its scope is exact safe-integer monotonic timing and identity/count agreement; it does not validate nanosecond epoch precision, monitoring health, authenticity or capacity certification. The [JSON evidence](KAFKA_STUDY.json) binds the final auditor hash to the raw trace SHA256 `55c36d2e41cfde5292504e8eba263ff5b54cad9d70507d730ecedef500eedd53`.

```shell
node scripts/audit-trace.mjs --trace artifacts/kafka-soak-study/runs/consume64-vector-worker4-soak/repeat-00/measurement/observations.jsonl --summary artifacts/kafka-soak-study/runs/consume64-vector-worker4-soak/repeat-00/experiment.json
```

**Three conclusions must remain separate:**

- **Delivery accounting passed:** every measured broker-acknowledged input reached a scored or explicit-expiry output; the inner measurement audit is valid.
- **The declared SLO failed:** 92.237% is below 99%, and scored-result p99 305.4841 ms exceeds 250 ms. Observed throughput over ten minutes is not the same as a sustained SLO-compliant capacity pass.
- **The composite control gate failed:** twelve monitoring RPC errors make the outer experiment invalid under its unchanged resource-evidence rules, despite clean source/output identity accounting.

### Resource and host context

There were 588 complete in-window partition-lag samples. Sampled total committed lag went from 495 to 114, peaked at 6,689, and had a descriptive negative slope. Reducing lag is not a timeliness proof: expiry processing can also reduce it. Aggregate worker RSS stayed approximately **1.03–1.09 GB**; shared pages may be counted more than once. Worker CPU deltas averaged about 0.73 logical-core equivalents across the available sample interval, not 73% of the whole machine.

Source audit RSS grew from approximately 0.96 GB to 3.30 GB, consistent with the explicitly bounded O(N) retained-audit design. This is harness memory, not evidence of a worker memory leak or a memory-constant telemetry service.

The independent monitor supplied 589 one-second host-load samples whose end timestamps fall in the measurement window: sampled mean CPU load was about **27.96%**, ranging from 13.60% to 57.99% across the whole host; minimum available memory was approximately 30.64 GiB. The first interval partly overlaps warm-up, so this is not an exact time-integrated 600-second average. Affinity limits are not exclusive reservations. These observations establish neither an idle host nor sole causation for the missed deadlines.

## 8. Figures and retained evidence

![All repeated-run observations, including invalid runs](kafka-figures/repeated-goodput.png)

Hatching and red marks retain invalid/incomplete evidence. Run-level Student-t intervals are descriptive; normal approximations can extend outside physical bounds and do not repair invalid controls. This is not a causal speedup plot.

![Ten-minute sampled committed lag](kafka-figures/soak-lag.png)

The backlog receded after early spikes, but the run still missed its deadline SLO. Low final lag must not be substituted for deadline coverage.

Additional exports: [repeated latency](kafka-figures/repeated-latency.svg), [repeated lag](kafka-figures/repeated-lag.svg), [soak goodput](kafka-figures/soak-goodput.svg), [soak latency](kafka-figures/soak-latency.svg), [soak lag SVG](kafka-figures/soak-lag.svg). The [JSON summary](KAFKA_STUDY.json) includes all twenty numerical run records, paired contrasts, control fingerprints, resource summaries, resumption journal and soak accounting. Full raw observations and copied source/lock snapshots remain locally under ignored artifact directories and can be regenerated with the checked-in commands.

## 9. Reproduction and claim limits

Follow the [streaming guide](../STREAMING.md) with the locked environment. Use a new output directory and an otherwise quiescent reference host for a capacity run. Keep data/model/worker/source CPU controls fixed, and inspect validity flags, source fidelity, deadline coverage, per-partition lag, memory and exact identity accounting before citing a result.

The evidence supports a working, real-model, crash/replay-tested streaming system and a ten-minute **observed** goodput of 2,305.89 timely predictions/s under the reported conditions. It does **not** support a generic 12% reliability improvement, production ad revenue, HTTP thousands-of-requests/s, SQLite throughput, replicated resilience, or a clean SLO-compliant/peak-capacity certificate. The next capacity-validation step is the same frozen workload on a quiescent reference host; it must retain failed attempts rather than search for a favourable headline. No admissions outcome or novel serving algorithm is established by this project alone.

A concise evidence-safe project description is: **Built a Kafka/FastAPI CTR inference prototype with XGBoost batch scoring, parallel workers and crash/replay-tested result accounting; evaluated 1.5 million requests over ten minutes.** If including the numerical throughput, also state the 92.237% deadline coverage and failed 250 ms SLO rather than presenting a selected rate as certified capacity.
