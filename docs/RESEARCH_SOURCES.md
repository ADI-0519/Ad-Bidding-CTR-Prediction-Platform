# Primary-source research register

Researched 2026-12-05. Links support background facts and methodological decisions, **not achieved performance for this repository**. Configuration values and target SLOs in the plan are proposed experiments. Live documentation is mutable; implementation must pin actual software and dataset revisions.

## Serving and domain

- **R1 — [Clipper: A Low-Latency Online Prediction Serving System, NSDI 2017](https://www.usenix.org/conference/nsdi17/technical-sessions/presentation/crankshaw).** Prior work on modular serving, batching and model selection. Establishes that batching is not itself a novel contribution.
- **R2 — [Serving DNNs like Clockwork, OSDI 2020](https://www.usenix.org/conference/osdi20/presentation/gujarati).** Motivates predictability and explicit request-level latency objectives. Its GPU/DNN results must not be transferred to CPU XGBoost.
- **R3 — [InferLine: ML Prediction Pipeline Provisioning and Management for Tight Latency Objectives](https://arxiv.org/abs/1812.01776).** Relevant prior work on batch/replication choices and pipeline provisioning under latency constraints.
- **R4 — [IAB Tech Lab OpenRTB 2.6 specification](https://github.com/InteractiveAdvertisingBureau/openrtb2.x/blob/main/2.6.md).** `tmax`, auction type, impression floors and CPM bid units. We propose an inspired subset, not full compliance. The default auction type in a protocol is not evidence of current market prevalence.
- **R5 — [FastAPI concurrency and async/await](https://fastapi.tiangolo.com/async/), [Uvicorn settings](https://uvicorn.dev/settings/).** Concurrency versus CPU parallelism; bounded server admission. Uvicorn's concurrency limit returns 503 when exceeded; application queues must also be bounded.

## Transport and delivery semantics

- **R6 — [Apache Kafka Consumer API](https://kafka.apache.org/41/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html).** Conventional consumer groups, partition ownership and offset handling. The design does not assume new share-consumer semantics.
- **R7 — [RabbitMQ Streams/Superstreams](https://www.rabbitmq.com/docs/streams), [quorum queues](https://www.rabbitmq.com/docs/quorum-queues).** Streams are retained, replicated, non-destructively readable logs with replay; quorum queues are a different work-queue abstraction. Kafka is recommended for fit, not on an unsupported assertion that RabbitMQ cannot replay or is always slower.
- **R17 — [Confluent Python client delivery guarantees](https://docs.confluent.io/kafka-clients/python/current/index.html).** Explicit offset control and the risk of committing before application completion; delivery callbacks and safe processing boundaries.
- **R18 — [Apache Kafka design: delivery semantics](https://kafka.apache.org/41/design/design/), [topic configuration](https://kafka.apache.org/41/configuration/topic-configs/).** Kafka-to-Kafka transaction scope and replication/ISR trade-offs. These are version-specific reference pages, not a decision to deploy that release unconditionally.
- **R19 — [confluent-kafka Python API](https://docs.confluent.io/platform/current/clients/confluent-kafka-python/html/index.html).** `Consumer.consume(num_messages, timeout)`, output delivery, commit and transaction APIs. An API returning a batch does not mean the batch is full or all outputs are durable.
- **R20 — [librdkafka configuration](https://docs.confluent.io/platform/current/clients/librdkafka/html/md_CONFIGURATION.html).** Distinguishes broker fetch/buffer settings from application inference batching. Do not copy Java `max.poll.records` into an ordinary Python consumer; current share-consumer features are separate.

## Datasets and ML

- **R8 — [Real-Time Bidding Benchmarking with iPinYou Dataset](https://arxiv.org/html/1407.7073).** Original dataset/schema and replay protocol, including winner-only feedback restrictions. CTR/bidding experiments must respect the observed population; losses are not labelled non-clicks.
- **R9 — [Dataset author's preparation repository](https://github.com/wnzhang/make-ipinyou-data).** Standardisation pipeline and pointer to the original UCL archive. **The archive link was inaccessible through the research browser; archive availability, rights, checksum and exact raw files remain unverified.** Code licence does not establish dataset rights.
- **R10 — [Criteo AI Lab: 1TB Click Logs](https://ailab.criteo.com/download-criteo-1tb-click-logs-dataset/).** Describes 24 chronological daily files, 13 integer/26 categorical features, undisclosed semantics and unequal clicked/non-clicked subsampling. Supports bounded chronological data use, not auction-profit or population-CTR claims.
- **R11 — [Author-hosted CriteoClickLogs release](https://huggingface.co/datasets/criteo/CriteoClickLogs).** The official Criteo page points here. At access the card listed 4.37B rows and CC-BY-NC-SA-4.0. Freeze revision and preserve chronology when selecting subsets; data is not yet acquired by this project.
- **R12 — [Original Avazu competition data](https://www.kaggle.com/competitions/avazu-ctr-prediction/data), [competition rules](https://www.kaggle.com/competitions/avazu-ctr-prediction/rules), [BARS authors' Avazu_x2 card](https://huggingface.co/datasets/reczoo/Avazu_x2).** Original data page produced no readable body in the research browser. BARS' derivative describes random splitting, so it must not be adopted for temporal claims without inspecting its preprocessing. Original download/terms are an acquisition gate.
- **R13 — [XGBoost categorical-data tutorial](https://xgboost.readthedocs.io/en/stable/tutorials/categorical.html), [model IO](https://xgboost.readthedocs.io/en/stable/tutorials/saving_model.html), [FeatureHasher](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.FeatureHasher.html).** Consistent categorical representation, supported model serialization and sparse feature hashing. Runtime recoding support is version/interface dependent; a frozen transform remains necessary.
- **R14 — [scikit-learn probability calibration](https://scikit-learn.org/stable/modules/calibration.html), [CalibratedClassifierCV](https://scikit-learn.org/stable/modules/generated/sklearn.calibration.CalibratedClassifierCV.html).** Calibration/fit separation and direct diagnostics; lower Brier/log loss alone does not establish better calibration. Temporal splits require an explicit protocol, not blind default cross-validation.
- **R15 — [Evaluating Model Calibration in Classification, AISTATS 2019](https://proceedings.mlr.press/v89/vaicenavicius19a.html).** Calibration evaluation has estimator and testing subtleties; ECE is not a universal reliability score.
- **R16 — [XGBoost prediction documentation](https://xgboost.readthedocs.io/en/stable/prediction.html).** In-place inference, prediction thread-safety limits and early-stopping iteration behavior. Native and estimator interfaces must be checked for equivalent served models.
- **R26 — [Ad Click Prediction: a View from the Trenches, KDD 2013](https://research.google/pubs/ad-click-prediction-a-view-from-the-trenches/).** Industrial CTR context, strong sparse linear approaches, calibration and practical feature/system considerations. A reason to include a serious LR baseline, not just a deep model for appearance.
- **R27 — [The Stationary Bootstrap, Politis and Romano, 1994](https://doi.org/10.1080/01621459.1994.10476870).** Background for resampling dependent sequences. A proposed time-block analysis must still disclose stationarity/drift limitations.
- **R28 — [Time Aggregation Features for XGBoost Models, 2026 preprint](https://arxiv.org/html/2601.10019).** Relevant overlapping work on temporal aggregation/CTR modelling. Preprint, not established peer-reviewed evidence of effectiveness; temporal features alone are not assumed novel here.

## Benchmarking and statistics

- **R21 — [k6 open versus closed workload models](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/open-vs-closed/).** Avoid response-dependent arrival suppression when characterising overload.
- **R22 — [k6 arrival-rate VU allocation](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/arrival-rate-vu-allocation/).** Preallocation and dropped-iteration accounting; scheduled rate can exceed actual generator capability.
- **R23 — [wrk2 author's implementation and methodology](https://github.com/giltene/wrk2).** Constant-rate testing and coordinated-omission-aware schedule-relative latency. Not automatically equivalent to k6 raw timings.
- **R24 — [Prometheus histogram/summary guidance](https://prometheus.io/docs/practices/histograms/).** Aggregatable histogram counts versus non-aggregatable client quantiles; informs global latency reporting.
- **R25 — [Rigorous Benchmarking in Reasonable Time, Kalibera and Jones](https://kar.kent.ac.uk/33611/45/p63-kaliber.pdf).** Repetition, variation and uncertainty in performance comparisons. Five runs is a proposed starting budget, not a universal statistical guarantee.

## Research synthesis versus verified facts

Additional measurement references used during implementation:

- **R29 — [Installed Kafka Python client timeout conversion](https://github.com/confluentinc/confluent-kafka-python/blob/v2.16.2/src/confluent_kafka/src/confluent_kafka.h).** Fractional-second poll timeouts are converted to integer milliseconds; a submillisecond value is not a precision sleep.
- **R30 — [Python 3.12 time](https://docs.python.org/3.12/library/time.html).** Windows high-resolution waits can still oversleep because of scheduling; perf_counter is system-wide on Windows since Python 3.10. The implementation records actual scheduling lateness rather than assuming timer resolution guarantees deadline delivery.
- **R31 — [Python cyclic GC](https://docs.python.org/3.12/library/gc.html).** Automatic cyclic collection supplements reference counting; callback diagnostics and temporary suspension have distinct semantics. The source-audit policy is bounded and restores prior state, and does not disable worker GC.

The source-backed facts above inform a **new proposed experimental design**. The two-path architecture, initial rate targets, CPU allocation, bounded-batch settings, scheduler heuristic, timeline and scope cuts are engineering recommendations, not claims copied from papers or results validated in this repository.

The original planning register did not establish implementation or performance. The project has since acquired a bounded real dataset, trained models, implemented the streaming system and completed the [reported experiments](results/KAFKA_STUDY.md). No 12% gain or clean SLO-capacity certificate has been established; preserve the distinction between source-backed background, implemented behaviour and actual experimental results.
