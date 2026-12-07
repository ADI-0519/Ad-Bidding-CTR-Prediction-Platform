# Research and implementation plan

Date: 2026-12-05; evidence update 2026-12-06. Status: **real-data modelling, HTTP prediction/bidding, Kafka scoring, durable collection and repeated/soak experiments implemented. The measured contention run failed its deadline/control gates; clean SLO-capacity validation remains unachieved.** See [development progress](DEVELOPMENT.md) and [streaming results](results/KAFKA_STUDY.md).

Companion documents: [benchmark protocol](BENCHMARK_PROTOCOL.md), [primary sources](RESEARCH_SOURCES.md).

## 1. Recommendation and research thesis

Build **a reproducible, deadline-aware CTR serving and simulated bidding platform**, not a collection of infrastructure demos. Use Kafka, FastAPI, and CPU XGBoost. Make the principal contribution a controlled systems study:

> Under a fixed compute budget and fixed trained model, how do batch formation and process/thread allocation change the number of useful predictions delivered within a deadline, especially during bursts and recovery from worker failures?

The ML contribution is independently credible evaluation: leakage-safe temporal splits, a strong linear baseline, probability calibration, and consistent training/serving transformations. An optional extension links model complexity to the quality/latency Pareto frontier.

This is an empirical research project, **not a claim of a new serving algorithm**. Batching and latency-aware serving already have substantial literature, including Clipper, Clockwork, and InferLine [R1–R3]. Their published hardware/workloads do not predict this project's XGBoost performance.

The admissions value is a question the author can defend with experiments: why throughput increased, when it did not, which bottleneck moved, and what guarantee survives a crash. A dashboard and a large headline RPS are supporting material, not the contribution.

After clarification, target programmes are Imperial Computing (AI and ML) and UCL Machine Learning. The applicant already studies AI at KCL and has substantial research/engineering evidence. The [programme and portfolio assessment](ADMISSIONS_FIT.md) therefore prioritises a bounded reproducible ML-systems experiment; adaptive scheduling and other extensions below are optional, not the core delivery scope.

## 2. Existing evidence and claim policy

At inspection, the repository contained only a short README describing intended features. No services, models, tests, load traces, or measured results existed.

The CV's completed-project wording gets ahead of the available evidence. Do not retain “12% reliability” as a fact or design experiments until some metric improves by 12%. Choose the endpoint and baseline first; publish the outcome even if it is smaller or negative.

Keep three quantities distinct:

- **Predictive quality:** held-out log loss, ranking performance, and probability calibration.
- **Operational reliability:** valid results delivered by their deadline at a specified load.
- **Delivery correctness:** accepted input IDs reconciled to outputs or explicit terminal dispositions after failures.

One cannot stand in for another. Until implementation and measurement, describe the work as in progress. Completion now will not establish that earlier results or earlier deployment existed.

## 3. Scope and domain contract

An exchange simulator sends an auction opportunity. The bidder estimates P(click | request, candidate ad), computes a bid, and returns it within the request's remaining time. Separately, a durable streaming scorer processes replayed opportunities and publishes scored events. Both paths use the same inference bundle.

Start with **one impression and one candidate ad per request**. One successful request therefore corresponds to one CTR prediction. Later multi-candidate experiments must report both requests/s and predictions/s, including candidate-count distribution.

The OpenRTB-inspired adapter supports request identity, impression identity, auction type, currency, floor, and `tmax`. OpenRTB defines `tmax` including Internet latency and bid prices as CPM; this project does not implement the full exchange standard or creative-serving ecosystem [R4]. Model features remain an explicitly versioned internal schema: anonymous dataset columns must not be invented as real OpenRTB attributes.

**Initial non-goals:** live advertising integrations, real money, a production DSP, full OpenRTB compliance, optimal auction bidding, a new CTR architecture, multi-region HA, and causal claims about commercial revenue.

## 4. Architecture: two paths with separate evidence

```mermaid
flowchart LR
    H[Open-loop HTTP generator / exchange simulator] --> A[FastAPI admission + deadline]
    A --> O[Bounded local scheduler + scorer]
    O --> B[Calibration + bid policy]
    B --> H
    B -. decision events .-> D[Kafka decisions]
    G[Rate-controlled replay generator] --> K[Kafka score-requests]
    K --> W[Consumer / scorer processes]
    W --> S[Kafka scored-events]
    W --> Q[Kafka terminal outcomes / DLQ]
    S --> C[Collector + idempotent analytics sink]
    D --> C
    M[Versioned inference bundle] -.-> O
    M -.-> W
```

### Synchronous path

FastAPI validates the request, establishes a local monotonic deadline, admits only bounded work, obtains a prediction, calibrates it, and returns a bid/no-bid decision. No database query is required per prediction. Each server process loads and warms its immutable inference bundle once.

Begin with one bounded inference executor per API process. Python preprocessing and native scoring must not run as an unbounded blocking operation on the event loop. `async def` enables I/O concurrency, not automatic CPU parallelism [R5]. Add a local size-or-time batch scheduler as a measured treatment, not as a prerequisite for a working API. Across server processes, batches are local; there is no hidden global batching queue.

Return explicit overload/deadline outcomes rather than fake CTRs. A policy no-bid after successful scoring is a valid auction decision; overload rejection is not a completed prediction. Keep separate counters.

### Kafka streaming path

A replay producer writes **score requests**, not already-scored online decision logs. Workers in one consumer group perform bounded batch transforms and inference, then publish scored results. Independent groups support collection/analytics and replay experiments.

Use one consumer/scorer process with one immutable model and one in-flight batch as the initial worker unit. Multiple processes provide parallel inference without a central dispatcher, per-event process-pool submission, or unnecessary IPC. In conventional consumer groups, active consumers are constrained by partition ownership [R6].

This demonstrates batched Kafka consumers. It is **asynchronous streaming inference**, not proof of synchronous auction latency. A future `202 Accepted` endpoint, if implemented, reports acceptance only.

Do not automatically rescore online decisions or count input, output, and telemetry records as separate predictions. Any shadow rescoring is a named experiment excluded from serving-capacity claims.

### Logging durability is deliberate

Default online profile: emit decision events through a bounded background producer queue. The bid response does not wait for the broker. Process failure can lose unacknowledged telemetry; measure dropped events. This profile cannot claim lossless logging of every returned bid.

Optional durable profile: wait for broker acknowledgement before returning a scored decision, or return failure if publication cannot meet the deadline. Benchmark the latency cost. This still is not an atomic transaction between a client observing an HTTP response and a Kafka write: response loss/retries create ambiguity. Stable IDs and downstream deduplication remain necessary.

Do not add a PostgreSQL outbox to every synchronous score by default. It introduces another critical-path dependency and should follow a demonstrated durability requirement.

## 5. Technology decisions

| Decision | Recommendation | Alternative / reason deferred |
|---|---|---|
| Transport | Kafka conventional consumer groups: retained replay and independent readers fit the study | RabbitMQ quorum queues fit work distribution; RabbitMQ Streams/Superstreams also support replay and are credible alternatives [R7] |
| Two brokers? | Kafka alone | Adding RabbitMQ alongside it does not answer the research question |
| Python client | Version-pinned `confluent-kafka`; explicit delivery callbacks and offsets | Change clients only if profiling justifies it |
| API | FastAPI with typed validation, persistent connections | gRPC is an optional later transport comparison |
| Model | CPU XGBoost and serious logistic-regression baseline | DeepFM/DCN/transformers are not required for the systems contribution |
| Parallelism | Independent processes, one native inference thread initially | Threads and other allocations are comparators; processes need not always win |
| Features | Self-contained request features, immutable fitted transforms first | Redis/Feast introduces online-state/freshness questions; defer |
| Storage | Parquet manifests/results; batched idempotent PostgreSQL analytics sink | No synchronous row insert per prediction; no ClickHouse without measured need |
| Observability | Prometheus + Grafana, sampled structured traces | A Dash application duplicates presentation work |
| Deployment | Reproducible Linux/container profiles; WSL2 for development | Kubernetes, service mesh, Terraform and managed brokers are not prerequisites |
| Tracking | Versioned configurations, checksums, JSON/Parquet outputs | Add MLflow/DVC if manual tracking becomes insufficient |
| Schema | Versioned envelope and feature schema, JSON initially | Protobuf/Avro + registry only when measured cost/evolution warrants it |

Choose compatible maintained package/image versions during implementation, then lock versions/digests. Do not guess latest releases in the plan. Kafka uses KRaft; do not create a new ZooKeeper-based deployment.

## 6. Dataset decision and acquisition gate

**Preferred integrated dataset: iPinYou**, initially campaign 1458 for end-to-end development, then other campaigns for evaluation. It connects request context, timestamps, clicks, and historical auction prices [R8]. This is more coherent for bidding than inventing market-price semantics for anonymous CTR features.

**Access gate:** the author's preprocessing repository points to a UCL archive, but that archive was not accessible through the research browser. The paper/repository were readable; the data has **not** been downloaded or checksum-verified [R9]. First validate a permitted download, provenance, original terms, checksums, timestamps, and labels. The preprocessing code's licence is not the data licence. Preserve raw timestamped records: derived sparse formats can discard temporal information.

If a usable iPinYou source cannot be validated promptly, use **a bounded chronological Criteo 1TB subset** for the ML/systems study and label auctions semi-synthetic. Criteo's official page links to its author-hosted Hugging Face release [R10–R11]. Record revision and day mapping; do not assume repackaged Parquet shards preserve raw chronology.

| Dataset | Role | Interpretation boundary |
|---|---|---|
| iPinYou | Preferred integrated CTR and bidding replay | Historical losses lack observed click feedback; cannot establish the benefit of newly winning those auctions |
| Bounded Criteo 1TB subset | Accessible fallback / optional scale replication | Undisclosed feature meanings and unequal class subsampling; sample-domain calibration is not automatically population CTR |
| Original timestamped Avazu | Optional independent temporal replication | Download/rules need validation; original data page had no readable body during research. Do not use a random-split derivative for chronological claims [R12] |

No terabyte download is needed to test thousands of predictions/s. Start with a manageable corpus, preserve realistic categorical distributions, and use identified replay occurrences for sustained load. Repetition is acceptable systems stress, not independent new ML evidence. Report corpus size, repeats, cache settings and warmed-state limitations.

## 7. ML protocol

### Leakage-safe data contract

Freeze source revisions, checksums, eligibility, row counts, prevalence, dates/campaigns, duplicate policy and sampling before training. Outcomes/clearing prices never enter serving features.

For iPinYou, CTR evaluation uses eligible historical impressions with observed feedback. A loss is **not** a non-click. Allow only request-time calendar, campaign/creative, site/slot, browser/device, geography and valid floor features. Exclude log type, outcome, historic bidder price, paying price, post-impression-only fields, and near-unique request/user/IP identifiers initially. Audit the raw schema rather than trusting column position.

Use four ordered periods: **fit → tune/early-stop → calibrate → untouched future test**. Preserve an official future test period when available; subdivide development data only. Freeze exact boundaries after auditing positive counts, before final-test evaluation. Sparse iPinYou clicks may require expanding campaigns or a predeclared pooled calibrator; avoid unsupported subgroup estimates and tiny campaign-specific calibration sets. Expand within the same season initially: campaigns span different calendar periods, so an October-trained model/calibrator cannot support a June future-test claim. All pooled fitting and calibration data must precede the evaluated test interval.

Criteo fallback: choose named chronological days and a label-independent deterministic sample within each day; publish day boundaries. Chronology does not supply precise within-day arrival intervals; load timing remains synthetic.

Historical label aggregates use only feedback **available before the decision**, not all earlier impression labels. No full-corpus target encoding. If click-arrival times are absent, injected delay is synthetic. Stateful features/delayed-label learning are stretch work.

### Model ladder

1. Constant training-prevalence predictor: sanity check, not the sole improvement comparator.
2. Regularised LR: field-namespaced sparse hashed categories and numeric transforms; tune hash dimension/regularisation within a recorded budget.
3. CPU histogram XGBoost: tune depth, tree count, learning rate and regularisation within a recorded trial budget.
4. The same XGBoost plus held-out sigmoid calibration, predeclared for confirmatory evaluation. Isotonic is exploratory unless an additional calibration-selection holdout or nested temporal procedure is specified; never select the calibrator by its own in-sample calibration-fit loss. Adequate positive support is also required.

Initial implementation decision: LR and XGBoost use the **same field-namespaced sparse hashing representation**, explicit missing indicators and signed-log numeric values. Its schema is inferred from fit data only and frozen; unseen categories hash without refitting, while unknown fields/type drift fail. This keeps the first model-family comparison representation-controlled. Hash collisions are a documented trade-off. Native categorical XGBoost with train-derived rare/missing/OOV vocabularies remains a later alternative, not the implemented default. User-tag lists need a declared representation before an iPinYou adapter can use them.

Native categorical splits require consistent encoding and serialization [R13]. A single integer hash used as a continuous number is not the default design.

Keep observed test prevalence. No oversampling or class weighting by default for probability estimation. Any training subsampling/weighting needs a declared correction/calibration analysis; never balance the test set for a better score.

### Metrics and uncertainty

Primary: mean binary **log loss** on the frozen future test versus tuned LR. Secondary: ROC-AUC, PR-AUC with prevalence, Brier score, mean predicted versus observed CTR, calibration diagrams with bin support, campaign/day slices. Predeclare ECE bins and show sensitivity instead of choosing bins for a desired gain.

Lower Brier/log loss alone does not prove better calibration: these combine discrimination and reliability [R14–R15]. No threshold-accuracy headline for rare clicks.

Use paired contiguous-time-block uncertainty for model differences, block-length sensitivity, and campaign/day results. Intervals are conditional on the observed period; a block bootstrap does not solve arbitrary drift or establish future commercial performance. Final-test-driven retuning invalidates confirmatory claims.

### Artifact and serving fidelity

Bundle model JSON/UBJSON, feature order/types, vocabularies/hash algorithm/seed, transforms, calibrator, selected boosting iteration, policy, dependency lock, training manifest, hashes and golden examples.

Compare `inplace_predict` with wrapper/DMatrix paths when compatible. Bypassing DMatrix construction may help, but native inference must preserve early-stopping iteration selection [R16]. Train offline; never mutate a live bundle. Load/warm once. Verify offline/single/batch/HTTP/Kafka prediction agreement with a declared tolerance, including missing/OOV cases. No SHAP in the hot path.

## 8. Streaming contracts and correctness

Proposed topics: `ctr.score-requests.v1`, `ctr.scored.v1`, `ctr.terminal.v1`, `ctr.dlq.v1`, `auction.decisions.v1`. Add feedback topics only with an implemented consumer. These are proposed contracts, not existing infrastructure.

Envelope: schema version, experiment/run ID, source ID, unique replay occurrence/event ID, source sequence, historical event time, wall-clock emission time, deadline/TTL, feature-schema hash and requested bundle version. Results carry input identity, deterministic score ID, bundle versions, CTR, status and stage durations. Historical time, emission time and service deadline are distinct.

Balance keys for stateless scoring; impression IDs may join related events. Do not serialize all scoring by a small campaign set without a real state requirement. Keep partitions fixed within a comparison. Explore 12 partitions and 1/2/4/8 workers, not as proven optimal values.

**MVP: at-least-once processing with idempotent materialized results.**

1. Disable automatic commits and offset storage.
2. Consume a bounded batch; validate, transform, score.
3. Publish successes or explicit terminal/DLQ dispositions.
4. Wait for successful output delivery callbacks; producer enqueue is insufficient.
5. Commit the next offset only for the safe completed prefix per partition. Never pass unresolved earlier work.

Crash after output publication but before commit causes duplicates. Deterministic `(event_id, bundle_version)` score IDs and a unique sink key/upsert prevent duplicate materialized results. Producer idempotence does not deduplicate arbitrary application resubmission after restart [R17]. Pin versions per run so replay cannot silently switch models.

Preserve attempt outcomes separately from the logical result. A successful score followed by replay after its TTL can produce an expiry attempt; expiry must not overwrite an already-observed score. Reconciliation gives an existing valid score precedence for eventual completion, with timeliness determined by its **first valid collector observation**, not a later retry status or worker timestamp. A late score is still late. Audit conflicting outcomes explicitly; never use unrestricted last-write-wins status updates.

Initially process one bounded batch at a time. On revoked/lost ownership, never commit as a stale owner. Concurrent batches later require completion-prefix tracking and assignment-generation fencing. Expired records receive terminal dispositions before offsets advance; no silent discard. Offline backfill uses a separate no-deadline mode and is not real-time goodput.

Bound consumer buffers, batch bytes, producer buffers, pending callbacks and executor tasks. Pause intake under output pressure while keeping poll/rebalance processing responsive. Leave backlog in Kafka, not unlimited Python lists. Bound transient retries; invalid records go to DLQ. Validate per record so one poison item need not fail a whole batch.

Kafka transactions are a later comparator for atomic Kafka-output/input-offset updates with downstream `read_committed`. They do not include SQL, HTTP or budget side effects [R18]. Never call the whole platform exactly-once.

### Initial configuration hypotheses

| Layer | Candidate starting point | Caution |
|---|---|---|
| Producer durability | Explicit idempotence and `acks=all` | Hold fixed across treatments |
| Producer batching | `linger.ms` 1–5; LZ4 versus none | Wait counts in end-to-end latency |
| Consumer | `consume(num_messages=B, timeout=...)`, explicit offsets | Actual batches may be smaller than B |
| Inference batch | Candidate maxima 1/16/64/256 | Not broker fetch-byte batching |
| Flush wait | Candidate 1/5/10 ms | Fetch, poll and producer waits accumulate |
| Native threads | One per worker initially | Compare under a fixed total CPU budget |
| Poll interval | Batch/retry bounded well below maximum | Heartbeats do not justify indefinite poll stalls |
| Durable topology | RF=3, minimum ISR=2, no unclean election | One-host replicas cannot tolerate host failure |
| Development | One broker, RF=1 | No HA claim; benchmark separately |

Use librdkafka names, not blindly copied Java settings: ordinary Python batching uses `consume`, not Java `max.poll.records` [R19–R20].

Set age **and byte** retention budgets. 5,000 events/s × 1,000 bytes is approximately 5 MB/s or 432 GB/day for one topic before compression/replication. Inputs, outputs and replicas multiply it. Archive evidence outside short-lived topics; never retain unlimited test traffic.

## 9. Throughput reasoning and proposed scheduler

For batch size B, workers W and full worker service time T(B):

`ideal worker-stage capacity ≈ W × B / T(B)`

This is a model, not a result. Overall capacity is bounded by transformation, serialization, broker I/O, output acknowledgements and sink throughput. A compact tree model may not be the bottleneck: use a cheap-scoring-stub ablation to test that narrative. Stable lag and bounded memory are essential.

Expected batch fill time after the first record is roughly `(B−1)/λ` at local Poisson arrival rate λ. At 2,000 requests/s across four workers, each receives about 500/s; filling B=64 takes about 126 ms. More processes can shrink realized batches and increase timer flushes.

- Establish single-record performance first.
- Separate fetch/network batching from vector inference.
- Flush on **size or time**, never only when full.
- Measure realized batch sizes and queue wait.
- Jointly budget processes × native threads; reserve resources for the rest of the pipeline.
- Profile before adding a GPU or changing transport.

### Deadline-aware extension, after baselines

Maintain a conservative empirical service estimate S(B), output reserve R and oldest deadline d. Flush on size, max wait, or when `now + S(B) + R` approaches d. Bound queue count/bytes; expired requests get explicit terminal status and remain in the miss denominator.

This heuristic cannot guarantee deadlines under arbitrary variance. Compare against a tuned size-or-time baseline on held-out load traces with identical models/resources. Publish negative results if it does not improve the Pareto frontier. Existing serving papers motivate the study but their gains cannot be borrowed [R1–R3].

## 10. Bidding and feedback without false business claims

The bidder sees request-time data only. The simulator owns held-out labels and clearing prices. Never share ground-truth-bearing objects with inference code.

Start with constant bids and development-tuned linear pCTR bids. For semi-synthetic value-per-click bidding, `value_CPM = 1000 × pCTR × value_per_click`; shading/multipliers are assumptions, not an optimality claim. Test currency, rounding, ties, floors and no-bid reasons. Audit historical iPinYou price conversion rather than treating integers as dollars.

Keep second-price historical replay and first-price synthetic auctions separate. Report replay clicks/spend/win rate/eCPC/budget exhaustion, never actual revenue or causal uplift. Unseen historical-loss outcomes cannot be imputed as zero or presented as evaluated [R8].

Strict budgets in the initial simulator use a sequential authoritative ledger with pre-charge checks and idempotent notices. High-throughput scoring does not establish distributed budget enforcement. The initial online bidder is stateless regarding real spend; cached shared counters are not strict global budgets. Atomic reservations/reconciliation would be separate future work.

Use historical labels for replay, not clicks sampled from the model being evaluated. Synthetic clicks, if needed, come from an independent frozen simulator. Delayed-feedback/drift experiments explicitly describe injected mechanisms and reveal labels only at arrival time.

## 11. Benchmark objectives and hardware

**Targets, not promises:**

| Profile | Proposed confirmatory objective | Completion boundary |
|---|---|---|
| HTTP | ≥2,000 unique deadline-valid scores/s; client p99 ≤100 ms; ≥99% deadline success at steady load | One candidate scored and response received |
| Kafka | ≥5,000 unique deadline-valid scores/s; source-to-result p99 ≤250 ms; ≥99% deadline success; stable lag | Durable output observed by collector |
| Recovery | Reconcile every acknowledged valid input after drain; report terminal failures/duplicates | Complete identity accounting |

These are separate tests, not simultaneous capacity claims. For the primary profile, HTTP deadline is actual client send +100 ms and Kafka deadline is original producer emission +250 ms. Never reset TTL on retry, admission or consumption. Report generator scheduling delay separately. These budgets are study choices; a lower request `tmax` takes precedence and is a separately declared workload. Report goodput, SLO attainment and tail latency together. Merely offering 2,000/s with 99% timely success yields only 1,980/s goodput, so it does not pass the 2,000/s goodput objective.

Local inspection reported **Ryzen 9 9950X3D, 16 physical/32 logical cores, about 61.6 GiB usable RAM**. This supports CPU-first development, not a throughput claim. Inspect WSL/container quotas, storage and background interference before runs. Record SMT, CPU frequency policy, affinity and cache/CCD placement when relevant to repeatability.

Use a fixed scorer allocation, e.g. 8 physical cores, for worker comparisons; account separately for broker/API/sink and whole deployment. Run primary HTTP and Kafka profiles independently. A co-located generator needs its own resource budget and headroom; a second machine is preferable for network-inclusive evidence. Cloud rental is optional and not authorised here. Separate local-loopback and cross-host results.

Detailed controls, statistics, fault tests and gates: [benchmark protocol](BENCHMARK_PROTOCOL.md).

## 12. Roadmap and exit gates

Assume **4–6 focused weeks**, pending actual availability. Order by dependencies and evidence, not demo appearance.

| Stage | Work | Exit evidence |
|---|---|---|
| 0: acquire/specify | Data rights/access, audit, schema, metrics, resource budget | Acquisition/split manifests and frozen experiment specification |
| 1: offline science | LR/XGBoost, temporal validation, calibration, export | Reproducible evaluation, model card, golden cases, quality table |
| 2: vertical slice | Single-record API, simulator, one Kafka worker, collector | Working request through both paths; ID reconciliation |
| 3: throughput | Batching, worker/thread controls, bounded backpressure, profiling | Stable-lag curves, stage timings and controlled ablations |
| 4: reliability | Safe offsets/dedup, rebalance, sink stall, poison/fault tests | Reconciled fault traces and documented guarantee scope |
| 5: focused extension | Deadline-aware batching OR model-complexity frontier | Held-out comparison to tuned baselines, including negative outcomes |
| 6: evidence package | Repeated confirmatory runs, soak, plots, report/demo | Reproduction bundle and result-dependent CV wording |

For 2–3 weeks, omit adaptive scheduling, stateful features, extra datasets and replicated-broker experiments. Keep the complete baseline, temporal ML evaluation, batching/parallelism ablations and fault accounting. With more time, extend one coherent axis, not every deferred technology.

### Proposed structure after implementation

This is a plan, not a list of existing files:

```text
src/ctr_platform/
  contracts/        # API/event/feature schemas
  features/         # shared fitted transforms
  training/         # audits, temporal fit/calibrate/evaluate
  inference/        # immutable bundles and schedulers
  api/              # synchronous bidding/admission
  streaming/        # producers, workers, offsets, collector
  auction/          # policies, independent simulator, ledger
  observability/    # metrics and sampled tracing
configs/            # named reproducible profiles
infra/              # development / replicated topology
benchmarks/         # controlled HTTP/Kafka generators
tests/              # parity, contracts, offsets, dedup, faults
docs/               # design and paper-style report
artifacts/          # small reports/manifests; large blobs external
```

Add installation/build commands only when they work. CI covers small-fixture parity, contracts and Kafka integration; shared-runner performance is not headline evidence. Lock the supported Python/package environment during implementation.

## 13. Final deliverables and admissions presentation

- Reproducible vertical slice and short architecture/demo video.
- Paper-style report: hypotheses, related work, controls, results and threats to validity.
- Figures: throughput/load, p99/load, goodput/batch/workers, lag/memory over time, fault recovery, calibration, and ML metrics.
- Fixed-model ablations isolating batching and parallelism, plus a stub to test whether scoring was the bottleneck.
- Exact commit/config/model/data hashes and raw per-run outputs; not screenshots alone.
- A detailed failure analysis, such as low-rate batch-fill delay or unsafe offset advancement.

Result-dependent CV template:

> Built a Kafka/FastAPI/XGBoost CTR serving and simulated bidding platform sustaining **[measured] unique predictions/s at p99 [measured] ms on [hardware]**; quantified batching and parallel-worker trade-offs under burst and fault tests.

If measured, separately state **[relative reduction] in held-out log loss versus [baseline] on [future split]**. Name calibration improvements by their actual diagnostics. Never relabel one endpoint generic “reliability.”

The research-grade standard is reproducible evidence that another person can interrogate. Neither an impressive stack nor this plan establishes an admissions outcome.
