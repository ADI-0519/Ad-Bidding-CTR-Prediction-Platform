# Spec 015: complete-study analysis and exportable research figures

Status: specified. Runtime evidence belongs in development progress.

## Scope

`analyze_study(root_dir, output_dir)` reads the predeclared `plan.json`, every scheduled run's experiment summary and resource trace, and writes an exclusive JSON report. `render_study(report, output_dir)` explicitly exports standard Matplotlib SVG/PNG figures; plotting is optional and never runs on import. Neither function runs Kafka or changes experiments.

## Contract

- **POP-1:** Retain every planned case/repeat, including missing, malformed and audit-invalid runs. Do not search for faster off-plan runs, silently exclude invalid numeric results, or impute missing results as zero throughput. Report planned n, observed metric count, valid count and incomplete count. Numerical descriptive summaries use all available finite values with their population count. Capacity evidence is incomplete if any planned run is invalid or incomplete.
- **STAT-1:** Report per-case goodput count/mean/median/min/max and a two-sided Student-t 95% confidence interval for the run mean when at least two observations exist. With zero/one observation the CI is null. These intervals use independent run-level variation, not a request bootstrap; they assume suitable independent, approximately normal run effects and do not solve drift or poor experimental controls.
- **STAT-2:** Report the mean of per-run p99 latencies and deadline-success fractions. Never label the mean of p99s a pooled request p99. Keep per-run values visible. Replayed rows and repeated system runs are not independent new ML examples.
- **PAIR-1:** If `baseline_case` is declared, pair treatment and baseline by repeat ID only at the same offered rate. Report treatment-minus-baseline goodput differences, available/valid pair counts, missing pairs and run-level Student-t 95% interval of paired differences. Include audit-invalid available numeric pairs descriptively; mark their inference/evidence limitations. Never select a new baseline after seeing results.
- **RESOURCE-1:** Filter raw resource observations to the declared half-open monotonic measurement window. Use only error-free complete partition-lag samples for lag summaries, with actual timestamps. Report total and per-partition lag start/end/max and descriptive least-squares slope; fewer than two distinct times yields a null slope. This is a sampled diagnostic, not a proof of queue stability.
- **RESOURCE-2:** Report in-window sum-of-worker-RSS start/end/peak and worker cumulative-CPU delta divided by elapsed sample seconds. Label the latter average CPU cores used, not percent utilization or cores allocated. RSS sums can double-count shared pages. Counter resets or changed PID sets invalidate CPU deltas rather than becoming negative utilization. Missing/insufficient resource evidence is explicit.
- **EVID-1:** Preserve run paths/statuses, input plan/run/resource hashes and recorded controls. Study-relative paths must remain inside the study root. Duplicate case/repeat schedule entries fail. Do not classify a short study as sustained or require a positive percentage gain. Record all available source/bundle IDs and flag inconsistent controls.
- **PLOT-1:** Explicit rendering produces goodput/run-variation, mean-per-run-p99 versus declared SLO, and measurement-window lag timelines as SVG/PNG. Include invalid/missing cases visibly. Do not overwrite existing figure artifacts, manufacture values for missing runs, or imply that inferential intervals account for all systematic error.

## Acceptance

Synthetic summary fixtures verify inclusion of invalid/incomplete runs, null one-run intervals, correct paired differences and Student-t arithmetic, explicit p99 population labelling, half-open resource filtering, lag slopes and CPU/RSS units. These fixtures do not establish performance evidence.
