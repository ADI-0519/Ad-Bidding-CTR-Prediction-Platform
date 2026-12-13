# Results index

Reports are grouped by question rather than treated as interchangeable
benchmarks. Every report retains its own model, source, resource profile and
completion boundary. Aggregate JSON and figures are linked from the reports;
failed controls and unstarted work remain part of the record.

## Latest selected-model studies

| Report | What it establishes |
|---|---|
| [Budget-specific selection and inference cost](BUDGET_SELECTION_STUDY.md) | Twelve trajectories, separate selection at four tree budgets, fresh 300k-record confirmation and paired encoded-cost observations. The smaller primary model has higher held-out loss; cost blocks are descriptive. |
| [Matched Linux HTTP deployment](LINUX_BUDGET_HTTP.md) | Eight paired 500/s cells and a separate ten-minute 400-tree soak under a one-CPU ceiling. Full-client SLO passed with busy, transport and late outcomes retained; not maximum capacity. |
| [Linux HTTP preflight failure](LINUX_BUDGET_HTTP_PREFLIGHT.md) | Original generation failed instrumentation before prediction load; retained separately from the repaired campaign. |
| [Linux Kafka clock gate](LINUX_KAFKA_CLOCK_GATE.md) | Both role probes reported anomalies and detailed export failed. New Kafka load was not released; unavailable anomaly details remain unknown. |

## Earlier prediction-quality studies

These use different confirmation partitions; they are not before/after tuning
baselines or independent training replicates of the latest study.

| Report | Question |
|---|---|
| [Single-parent model-size frontier](MODEL_SIZE_FRONTIER.md) | What changes when exact prefixes of one selected model share a tuned LR comparator? |
| [Calibration quality and cost](CALIBRATION_STUDY.md) | How do raw, sigmoid, isotonic and beta maps behave across held-out source partitions? |
| [Expanded ML evaluation](EXPANDED_ML.md) | Tuned LR versus raw/calibrated XGBoost on an 800k-record development/test design. |
| [Criteo pilot](CRITEO_PILOT.md) | Initial 40k-record convenience evaluation and acquisition provenance. |

## Historical Kafka operating points and comparisons

| Report | Scope |
|---|---|
| [Selected 400-tree ablation](SELECTED_MODEL_ABLATION.md) | Three valid ten-minute 2,500 offered/s operating points within an interrupted factorial campaign; no qualified complete optimisation effect. |
| [Selected-model qualification and feasibility](SELECTED_MODEL_SYSTEMS.md) | Closed qualification/ladder decisions, including an all-expired transport comparator. |
| [Native reference](NATIVE_REFERENCE.md) | Original 25-tree ten-minute 2,500 offered/s operating point under its recorded native profile. |
| [Native polling tail](NATIVE_POLL_TAIL.md) | Explicit source wait policy and its CPU cost before the reference. |
| [Original repeated study](KAFKA_STUDY.md) | Completed repeated runs and a ten-minute soak that failed its deadline/control gates. |
| [Failure attribution](FAILURE_ATTRIBUTION.md) | Cohort-level reconciliation of those original failures. |

The [instrumented two-minute 400-tree diagnostic](../specs/058-instrumented-coupled-pipeline-diagnostic.md)
is distinct from a sustained replicate or causal comparison.

## Diagnostics and unsuccessful attempts

These records explain measurement changes and unresolved failures. Their
component results are not substitutes for an end-to-end capacity result.

| Report | Investigation |
|---|---|
| [Prefix HTTP attempt](PREFIX_HTTP_STUDY.md) | Incomplete Windows comparison, dropped starts, forced cleanup and recorded isolation deviations. |
| [HTTP runtime diagnosis](HTTP_RUNTIME_DIAGNOSIS.md) | Reproduced Windows cleanup defect versus unproved overload causes. |
| [HTTP exploration](HTTP_EXPLORATORY.md) | Earlier separate client-response workload. |
| [Runtime hardening](RUNTIME_HARDENING.md) | Observation closure, placement continuity and retained later writer failure. |
| [Audit-writer comparison](AUDIT_WRITER_COMPARISON.md) | Writer-path diagnostics without an identified disk/OS cause. |
| [Queued-capture failures](QUEUED_CAPTURE_FAILURES.md) | Failed queued/buffered observation variants. |
| [Capture attribution](CAPTURE_ATTRIBUTION.md) | Matched capture component and coupled-pipeline boundaries. |
| [Instrumented source controls](INSTRUMENTED_DIAGNOSTIC.md) | Source scheduling/control failures with otherwise timely emitted work. |
| [Source encoding](SOURCE_ENCODING.md) | Prepared-source component evidence. |
| [Prepared-source pipeline](PREPARED_SOURCE_DIAGNOSTIC.md) | Failed prepared/split pipeline follow-up. |
| [Readiness-latched diagnostic](LATCHED_SOURCE_DIAGNOSTIC.md) | Source/collector readiness investigation. |
| [Observer pilot](PROCESS_MONITOR_PILOT.md) | Finite process-monitor pilot. |
| [Observer reference](PROCESS_MONITOR_REFERENCE.md) | Source-invalid reference and queued follow-up. |
| [Linux reference pilot](LINUX_REFERENCE_PILOT.md) | Failed timed pilot despite functional preflight/parity. |

For methods and reproduction boundaries, return to the
[documentation guide](../README.md#reproduction). Historical specifications and
evidence stay at their original paths; this index changes navigation, not results.
