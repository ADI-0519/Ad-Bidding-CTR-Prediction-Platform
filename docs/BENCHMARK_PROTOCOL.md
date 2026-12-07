# Benchmark and evaluation protocol

Original design: 2026-12-05. This document records the initial protocol and target
design space, not a declaration that every proposed experiment has been run.
Actual evidence is in the [streaming report](results/KAFKA_STUDY.md) and
[failure attribution](results/FAILURE_ATTRIBUTION.md). Prospective diagnostics use
[Spec 024](specs/024-arrival-and-observer-controls.md); HTTP uses the separate
[executable protocol](HTTP_BENCHMARK.md). Neither silently changes historical gates.

See [design plan](RESEARCH_PLAN.md) and [source register](RESEARCH_SOURCES.md). Freeze the confirmatory protocol after pilots and before final runs. Pilot-driven changes must be recorded; do not present exploratory best cases as predeclared findings.

## 1. Questions, hypotheses and controls

**RQ1:** Does vector batching raise deadline-valid goodput at fixed model and CPU allocation?

**RQ2:** When do more worker processes help, and when do smaller local batches, partition skew, native-thread oversubscription or shared-service bottlenecks cancel the gain?

**RQ3:** Does size-or-time batching outperform size-only batching on low/bursty arrivals? If implemented, does a deadline-aware flush heuristic improve the held-out goodput/latency frontier over a tuned size-or-time baseline?

**RQ4:** Does the delivery/accounting contract remain valid across worker interruption, output failure, poison inputs and rebalances?

**ML question:** How do LR, XGBoost and held-out-calibrated XGBoost compare on a genuinely future test period? This is not established by serving more traffic.

Hypotheses are falsifiable. Compact XGBoost might already score cheaply, extra workers might hurt, or the adaptive heuristic might not beat a simple timer. Publish such outcomes.

Freeze model bundle, features, input trace, payload distribution, topic count/partitions, acknowledgement/replication policy, serialization and total resource budget across each causal systems comparison. Baselines load/warm once and reuse connections, just like treatments. No deliberately handicapped model-per-request baseline.

## 2. Counting and completion boundaries

The primary unit is **one candidate scored per unique request/event occurrence**. Unique replay occurrence IDs distinguish repetitions of the same source row. Deduplicate outputs by event and bundle version; never count replay duplicates as extra useful predictions.

| Metric | Definition |
|---|---|
| Offered rate | Eligible requests/events scheduled by the source per second |
| Actual sent rate | Requests/events actually initiated by the generator |
| Accepted rate | Valid events acknowledged for processing; not scoring completion |
| Completed prediction rate | Unique finite, contract-valid predictions observed at the declared endpoint per second |
| Deadline-valid goodput | Unique valid predictions observed no later than their deadline, per measured second |
| Service deadline success | Timely predictions / all eligible actually sent requests; includes overload/timeouts/failures in denominator |
| Workload fulfillment | Timely predictions / all intended eligible scheduled requests; exposes generator misses too |
| Valid decision rate | Scored bids and scored policy no-bids; separately label no-bids without model scoring |
| Delivery accounting | Acknowledged IDs partitioned into unique successes, explicit terminal dispositions, and outstanding/unknown IDs |
| Duplicate rate | Extra result records with an already-observed logical score ID |

Result validity means identity/version match, expected feature contract, finite p in [0,1], and a complete result. It does not mean a single click outcome was “predicted correctly.”

HTTP completion: client receives the scored response, not an HTTP 202. Kafka completion: collector observes the durable scored output, not producer enqueue, input acknowledgement, or completion of the native predict call. Publish sink-durable throughput separately if PostgreSQL persistence is part of the stated end-to-end claim; Kafka-output capacity is not SQL-sink capacity.

For steady-state goodput, count completions observed within the measurement window. Separately follow the cohort scheduled within that window to its deadlines and final dispositions. A drain after the window never becomes timely steady-state throughput. Document the small boundary/cohort differences.

Maintain source-ID sets or an exact offline audit, not merely aggregate counters. After a bounded final drain, report all acknowledged IDs without silently excluding remaining backlog. Unknown acknowledgements after a producer timeout are a separate ambiguity class, not proven rejection or loss.

Keep retry attempts in an audit stream and reconcile each logical event/bundle deterministically. An existing valid score is never erased by a subsequent expiry attempt after replay. Eventual completion uses score existence; deadline validity uses first valid collector/client observation. Late completion remains late. Conflicting output dispositions are audited rather than hidden by a last-write-wins upsert. This rule makes successes/terminal/outstanding a partition of logical events, not a claim that attempt statuses cannot conflict.

## 3. Timing and instrumentation

Freeze service deadlines explicitly: **HTTP = actual client send +100 ms; Kafka = original producer emission +250 ms** for primary capacity runs. Lower HTTP request `tmax` takes precedence in separately declared workloads. Preserve original emission/deadline across retry, replay and worker admission; never grant a fresh TTL. Carry an absolute deadline with validated clock mapping, or a correctly decremented remaining budget, into local scheduling. The collector/client observation decides timeliness. Report generator scheduling delay and schedule-relative workload fulfillment separately; do not shift the origin to worker receive to make results look faster.

HTTP: report schedule-to-response and actual-send-to-response where instrumentation permits. k6 HTTP durations alone do not include every scheduler or connection wait. Report iteration/request timings and generator misses explicitly. The server's local budget must respect remaining time; a server-only duration is not the client deadline measurement.

Streaming observations: emission/scheduling, input broker acknowledgement, worker receive, transform, inference, output acknowledgement and collector observation. These are **not an invariably ordered additive chain**: worker receive can precede the input producer callback, and collector observation can precede the output callback. Measure causal local stage durations and acknowledgement spans independently. Preserve historical event time separately from wall-clock replay; it does not define service latency.

Use monotonic clocks for local intervals. Cross-host differences need clock synchronization/skew measurement, or a common source/collector clock with correlation IDs. Timing uncertainty matters at millisecond scales.

Record histograms/time series for:

- Whole-request/source-to-result latency, queue wait, preprocessing, native prediction, output wait, collection and sink write.
- Realized batch sizes, flush reason, batch assembly wait, input/output bytes.
- Consumer lag by partition, oldest work age, terminal/DLQ/retry/duplicate counts.
- Producer-buffer occupancy, in-flight tasks and admission rejection reasons.
- CPU, memory/RSS, throttling, process/thread count, disk/network and generator utilization.

Keep IDs out of high-cardinality Prometheus labels. Preserve them in bounded/sampled traces and exact run artifacts instead. Use histograms with buckets near the SLO or mergeable high-resolution distributions. Aggregate histogram counts; never average worker p99s [R24]. Per-run quantiles must remain visible even if a pooled distribution is also shown.

## 4. Load generation

### HTTP

Use k6 `constant-arrival-rate`, **exactly one scoring request per iteration**, persistent connections, realistic feature bodies and sufficient preallocated VUs. Publish VUs, timeouts, socket errors, actual starts, `dropped_iterations` and generator CPU. Open-loop scheduling avoids the closed-loop behavior where slower responses lower offered load, but does not guarantee the generator achieves its target [R21–R22].

Use wrk2 as an optional independent constant-rate, coordinated-omission-aware cross-check, not an excuse to treat k6's raw latency as schedule-corrected [R23]. Validate dynamic payload behavior if using it.

Do not sleep within arrival-rate iterations. No client retries for the primary measurement; retry experiments must preserve logical identity and report attempt amplification. Disable prediction caching unless cache behavior is itself an explicit treatment.

### Kafka

Use a deterministic rate-controlled producer and exact output collector. Preload or efficiently stream payloads so feature generation does not limit intended rate. Measure scheduling lateness and producer acknowledgements, not only loop iterations. Follow outputs to their declared endpoint.

Evaluate balanced keys and a separately labelled hot-key trace. Preserve realistic missingness/cardinality and corpus repeat count. Keep the source running during burst/failure tests; stopping it when workers slow hides the overload behavior.

### Traffic patterns

1. Steady arrival sweep: 100, 500, 1,000, 2,000, 5,000, 10,000 requests/events per second, stopping when later points are uninformative. These are test points, not promises.
2. Fixed-seed Poisson arrivals as an independent irregular-arrival workload where feasible.
3. Periodic burst: e.g. development-chosen 3× baseline for 5 seconds every minute; specify exact rate/duration before confirmatory runs.
4. Step overload: exceed capacity, return to baseline, measure recovery/lag drain.
5. Partition skew: reproducible concentration of keys at the same total offered rate.

Tune on development traces/seeds; evaluate final scheduling comparisons on held-out seeds/patterns. Synthetic replay stress is not a real production traffic trace.

## 5. Practical experiment sequence

### Stage A: correctness and profiling

Verify model-transform parity and end-to-end identity accounting first. Profile batch transforms, prediction and serialization independently, then the whole pipeline. Compare real scoring with a fixed cheap stub to locate the bottleneck. A stub's RPS is never advertised as XGBoost throughput.

### Stage B: efficient exploration

Candidate batches {1,16,64,256}, waits {1,5,10 ms}, workers {1,2,4,8}, native threads {1,2,4}. **Do not run the full Cartesian product.**

1. Profile one worker to select useful batch sizes and waits.
2. Scale the selected batching configurations under a fixed scorer CPU budget.
3. Test a few worker/thread allocations with comparable CPU quotas.
4. Sweep offered load and find the sustainable region.
5. Evaluate the optional deadline heuristic against the strongest simple baseline.

Start with 30–60-second exploratory points. They select configurations; they are not confirmatory sustained-load evidence.

### Stage C: confirmatory runs

Proposed starting protocol: 2-minute warm-up, 10-minute measured interval, then separately recorded drain; at least five independent runs for each principal comparison. Pilot variability may require more/longer runs. Randomize/interleave baseline and treatment order, pair trace seeds, and record model/cache/warm-up state. Repeated data rows do not make repeated requests statistically independent.

Run a 30–60-minute soak on the selected configuration. Save lag, memory and goodput by time window. Growing lag, monotonic memory growth or a generator that cannot send the load invalidates a sustainable-throughput claim. A low average lag can hide a stuck partition; inspect each partition.

Report p50/p95/p99, deadline misses, completed rate and goodput per run. Use independent-run variation for system effect intervals, not an IID bootstrap over millions of correlated requests. For tails, use per-run results and time-block sensitivity. Rigorous benchmarking must consider variation across repetitions [R25].

### Minimal ablation matrix

| Comparison | Isolated explanation |
|---|---|
| One-at-a-time vs batched, one worker | Batch amortization/vectorization |
| One batched worker vs multiple | Parallelism under the same total CPU allocation |
| Size-only vs size-or-time | Queue-wait penalty at low or bursty traffic |
| Size-or-time vs deadline-aware, if built | Scheduler contribution beyond tuned simple batching |
| Worker count × native threads | Oversubscription and allocation effects |
| Real score vs cheap stub | Whether scoring actually limits the pipeline |
| Balanced vs hot keys | Partition-skew sensitivity |

Report speedup with baseline value, not only a percentage. A better result with weaker durability, fewer features, smaller model or extra CPU is a different trade-off, not a clean batching gain.

## 6. Fault and accounting tests

Inject faults at deterministic boundaries when possible, alongside ordinary abrupt interruption. Check exact IDs after replay/drain. A fault test passes its accounting contract only if every accepted record has a justified disposition; terminal failures still count as failures, not successes.

| Test | Evidence required |
|---|---|
| Worker killed before output | Uncommitted work replayed; no missing accepted IDs |
| Worker killed after output acknowledgement, before input commit | Duplicate delivery observed/handled; no duplicate materialized score |
| Consumer restart/rebalance under load | Safe offsets and ownership; recovery time and per-partition lag |
| Output topic/broker unavailable | No commit past unpublished output; bounded buffers/retries |
| Analytics sink paused | Kafka backlog rather than unbounded application RAM; recovery after resume |
| Malformed schema/features | Stable DLQ reason; remaining records progress; no infinite poison loop |
| Deadline expiry while queued | Explicit terminal disposition; included in miss denominator |
| Model rollout | Immutable versions in every result; pinned-version jobs never silently switch |
| Single-broker restart | Outage/recovery only; not replicated resilience |
| Three-broker leader interruption, if deployed | Behavior under declared ISR/acks; no host/AZ resilience claim for one physical machine |

Report time to restore the SLO **and** time to clear backlog; these differ. Define restoration, e.g. three consecutive 10-second windows meeting the predeclared target. Do not hide that dropping expired work can reduce lag: report expiry and completion counts together.

## 7. ML and bidding evaluation

Freeze fit/tune/calibrate/test periods, feature eligibility and sample manifests before final evaluation. Enforce chronology across pooled campaigns/seasons: no later-season fitting or calibration for an earlier-season future-test claim. Predeclare sigmoid calibration for confirmatory results; isotonic requires an independent temporal selection procedure, not calibration-fit loss. Headline predictive improvement uses held-out log loss versus tuned LR, plus absolute scores and uncertainty. Calibration claims additionally need reliability diagrams/ECE support and prevalence-aware slices [R14–R15].

Report relative loss reduction as `100 × (loss_baseline − loss_treatment) / loss_baseline`. Do not call that accuracy or generic reliability. Report operational deadline-success changes as both absolute percentage-point differences and, if useful, relative miss reduction. Predeclare the formula and comparator; 12% is not a target.

For bidding replay, tune policies on development periods only and compare paired campaign/day outcomes over declared budget fractions. Respect units, strict spend checks, ties/floors and missing outcomes. No losing-auction labels invented as non-clicks. First-price synthetic results are separate from second-price historical replay. These are simulation/replay outcomes, not real revenue or unbiased causal policy estimates.

## 8. Proposed acceptance gates

These targets are provisional until the hardware/runtime pilot fixes the confirmatory profile; any revisions are transparent and frozen before final measurement.

- **HTTP capacity:** ≥2,000 unique deadline-valid one-candidate scores/s, client p99 ≤100 ms, service deadline success ≥99%, with achieved offered load and bounded memory.
- **Kafka capacity:** ≥5,000 unique deadline-valid scores/s, source-to-collector p99 ≤250 ms, service deadline success ≥99%, non-growing per-partition lag over the sustained run.
- **Fidelity:** all required golden/edge cases pass; served and offline predictions match within the predeclared tolerance for the identical bundle.
- **Recovery correctness:** zero unexplained missing acknowledged IDs after bounded drain; duplicates and terminal failures enumerated, not erased.
- **Quality:** a complete future-test baseline/model/calibration table and appropriate uncertainty. No mandatory 12% improvement or invented accuracy gate.
- **Reproducibility:** another run can reconstruct the environment, data slice, artifact and experiment. Shared CI performance does not substitute for this.

Do not claim both HTTP and Kafka target rates simultaneously from independent tests. If simultaneous operation is later tested, define aggregate load and resource allocations afresh. These are goodput gates: offering 2,000/s at 99% timely success yields 1,980/s, not 2,000/s useful capacity. Freeze an offered rate with headroom above the goodput target after pilots.

## 9. Evidence bundle and report

For each run retain: experiment ID, exact commit, lockfile/image digests, OS/WSL/kernel, CPU model/physical-core quota/SMT/affinity, RAM, storage, network topology, generator location, broker topology/settings, full effective config, feature/model/calibrator hashes, dataset revision/checksums/split and trace seed, start/end/warm-up times, command, raw timing/histogram data, counters, per-partition lag/memory and ID reconciliation.

Suggested report figures:

1. Offered, actual sent, completed and deadline-valid rates against offered load.
2. Client/source-to-result p99 against load, with the SLO line.
3. Goodput and realized batch size against batch/wait/worker allocation.
4. Component-time breakdown and real-model versus stub comparison.
5. Lag, memory, rejections and recovery across a fault timeline.
6. Future-test ML metrics, probability calibration, campaign/day variation.

Threats to validity: old/sampled datasets, winner-selection bias, synthetic arrival timing/auctions, repeated-row locality, limited positive clicks, temporal drift, one host/WSL interference, fixed-model scope, clock error and generator capacity. Document which claims each limitation restricts rather than appending a generic caveat.
