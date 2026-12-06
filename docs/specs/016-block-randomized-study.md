# Spec 016: block-randomized repeated Kafka study

A study configuration declares fixed data/bundle paths, shared deadline/phase/resource controls, named worker/batch/rate cases, repetition count and random seed before execution. Each repetition is a block with shuffled case order, keeping paired configurations near each other in time. Store the complete schedule before launching a worker; retain failed and invalid runs rather than selecting the fastest results.

Reuse run_experiment for process lifecycle and run_benchmark for measurement. Do not implement alternate scoring, transport or metric logic. Refuse existing study directories and unsafe case/path names. Validate all cases and record budgets before topic/process side effects. Every scheduled run gets a relative output path. A failed run is retained and later scheduled cases still run; interruption records incomplete status and propagates. This controller does not turn short exploratory durations into confirmatory evidence.

The caller chooses the process resource allocation explicitly. The controller must not silently widen CPU affinity; it forwards declared worker/source masks to the experiment's checked resource controls. Config and source fingerprints accompany each experiment. Statistical analysis is a separate step and includes invalid/missing cases with explicit evidence limitations.
