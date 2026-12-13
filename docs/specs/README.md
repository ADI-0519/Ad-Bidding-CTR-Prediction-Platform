# Specification index

These contracts record behaviour, boundaries and prospective experiment rules.
A historical status such as “specified” records the state when that document was
written, not the current implementation state. Use the [results index](../results/README.md)
and [development log](../DEVELOPMENT.md) for executed outcomes.

Numbered documents remain at their original paths because recorded experiments
may bind their exact bytes. This index groups them without rewriting those
contracts.

## Data, models and API

- [001: deadline and result accounting](001-result-accounting.md)
- [002: canonical data audit and chronological splits](002-data-audit.md)
- [003: real baseline training and portable inference](003-training-and-bundle.md)
- [004: bounded prediction API](004-bounded-prediction-api.md)
- [005: bounded official Criteo acquisition](005-criteo-acquisition.md)
- [006: simulated single-candidate value bidding](006-simulated-value-bidding.md)
- [007: reproducible local workflow](007-cli-workflow.md)

## Kafka delivery and experiment accounting

- [008: Kafka score jobs, results and poison-record audit](008-kafka-wire-contract.md)
- [009: serial vector-batch Kafka worker](009-serial-kafka-worker.md)
- [010: real Kafka replay and exact result measurement](010-kafka-benchmark.md)
- [011: durable append-only collector result store](011-durable-result-store.md)
- [012: real-broker acceptance and crash recovery](012-real-kafka-faults.md)
- [013: local Kafka experiment orchestration](013-local-kafka-experiment.md)
- [014: Kafka output collector with durable SQLite acknowledgement order](014-durable-kafka-collector.md)
- [015: complete-study analysis and exportable research figures](015-study-analysis.md)
- [016: block-randomized repeated Kafka study](016-block-randomized-study.md)

## Source timing and observation controls

- [017: bounded source-process GC pause diagnostics](017-source-gc-diagnostics.md)
- [018: precise absolute source pacing](018-precise-source-pacing.md)
- [019: bounded source-audit cyclic-GC policy](019-bounded-source-gc-policy.md)
- [020: separate scoring vectorization from Kafka batching](020-scoring-attribution-control.md)
- [021: study-owned Kafka namespace cleanup](021-study-topic-cleanup.md)
- [022: independent streaming trace recount](022-independent-trace-audit.md)
- [023: optional worker/model stage diagnostics](023-worker-stage-diagnostics.md)
- [024: prospective arrival fidelity and fresh bounded lag observation](024-arrival-and-observer-controls.md)
- [025: single-candidate HTTP open-loop load evidence](025-http-open-loop.md)
- [026: exact-integer failure-cohort diagnostics](026-coarse-trace-diagnostics.md)
- [027: source/collector audit-writer isolation](027-role-owned-audit-writers.md)
- [028: reusable independent worker-diagnostics analysis](028-worker-diagnostics-analysis-cli.md)
- [029: bounded manifest-driven Criteo sampling](029-manifest-sampling.md)
- [030: bounded off-pacing audit writes](030-bounded-queued-audit.md)
- [031: explicit binary audit-file buffers](031-explicit-audit-buffering.md)

## Expanded ML selection and evaluation

- [032: development-only fitting and shared native export](032-development-only-selection.md)
- [033: frozen temporal quality evaluation and conditional shard uncertainty](033-temporal-evaluation.md)
- [034: sealed expanded ML experiment](034-sealed-ml-experiment.md)

## Reference environments and process controls

- [035: bounded audit-capture component reference](035-capture-component-reference.md)
- [036: isolated reference-broker configuration](036-isolated-reference-broker.md)
- [037: share the existing explicit-sleep absolute pacer](037-shared-absolute-pacing.md)
- [038: isolated Linux reference runner, unchanged inference pipeline](038-linux-reference-runner.md)
- [039: explicit study comparison controls](039-study-environment-controls.md)
- [040: Linux pre-import placement and captured broker provenance](040-linux-process-placement.md)
- [041: bounded, reusable clock-coherence diagnostic](041-clock-coherence-preflight.md)
- [042: prepared immutable features for the replay source](042-prepared-replay-job-features.md)
- [043: stop querying collector assignment after readiness](043-collector-readiness-latch.md)
- [044: opt-in component capture-call wall/CPU attribution](044-matched-capture-cpu.md)
- [045: optional owned process for the existing resource sampler](045-process-resource-observer.md)
- [046: truthful native-runner environment evidence](046-native-runner-environment-ledger.md)
- [047: optional native-poll tail for absolute source pacing](047-native-poll-pacing-tail.md)

## Selected-model studies and runtime diagnostics

- [048: selected-model qualification and prospective paired study](048-selected-model-paired-study.md)
- [049: retain failed-run observations with explicit provenance](049-failed-run-analysis-provenance.md)
- [050: close observation runtime before untimed postprocessing](050-observation-runtime-closure.md)
- [051: opt-in stop after invalid campaign evidence](051-stop-on-invalid-campaign.md)
- [052: startup application probe without recurring benchmark JVM load](052-benchmark-startup-probe.md)
- [053: newly declared runtime-isolated confirmation](053-runtime-isolated-confirmation.md)
- [054: sampled runtime placement continuity](054-runtime-placement-continuity.md)
- [055: calibration under source-partition change and serving cost](055-calibration-quality-efficiency-study.md)
- [056: bounded fault-time audit-writer stack evidence](056-audit-writer-stall-diagnostics.md)
- [057: bounded capture-only stall diagnostic](057-capture-only-diagnostic.md)
- [058: one instrumented coupled-pipeline diagnostic](058-instrumented-coupled-pipeline-diagnostic.md)

## Calibration and encoded inference cost

- [059: numeric monotone calibration maps](059-calibration-maps.md)
- [060: sealed fixed-base calibration study](060-sealed-calibration-study.md)
- [061: versioned calibration in shared model inference](061-calibrated-model-bundles.md)
- [062: matched encoded-inference calibration cost component](062-calibration-efficiency.md)
- [063: separately declared available-CPU component follow-up](063-available-cpu-calibration-component.md)

## Model prefixes and HTTP comparison

- [064: frozen boosting prefixes and a development-only LR baseline](064-model-prefixes-and-lr.md)
- [065: sealed fixed-parent model-size study](065-sealed-model-frontier.md)
- [066: explicit frozen-parent prefix cost contract](066-prefix-cost-contract.md)
- [067: bounded paired HTTP comparison of fixed prefixes](067-paired-prefix-http-study.md)
- [068: finite HTTP drain budget](068-bounded-http-shutdown.md)

## Budget-specific selection and Linux validation

- [069: configuration selection at fixed boosting budgets](069-budget-specific-model-selection.md)
- [070: one bounded Linux HTTP reference cell](070-linux-http-reference.md)
- [071: cost measurement of independently selected tree budgets](071-independent-budget-cost-contract.md)
- [072: independently selected models on a bounded Linux HTTP service](072-tuned-budget-linux-study.md)
- [073: repair preflight instrumentation without changing the experiment](073-linux-observer-and-exit-repair.md)
- [074: clock precondition before a new Linux Kafka comparison](074-linux-kafka-clock-precondition.md)
