# Project scope

This is a CPU click-through-rate (CTR) prediction study with two serving paths:
synchronous FastAPI requests and asynchronous Kafka scoring. A simulated bidding
policy converts a predicted probability and supplied click value into a capped
bid. It does not connect to an advertising exchange.

## Research questions

- How do configuration selection and calibration affect held-out probability quality?
- What quality/cost trade-off remains when each tree budget is tuned separately?
- Can the selected artifacts meet a declared request deadline under a fixed local resource profile?

Log loss is the primary prediction metric. Brier score, ranking metrics and
calibration summaries give additional views; none is interchangeable with a
business outcome. Tuning, calibration and confirmation use separate source
partitions. Source labels do not establish original event arrival times, and
released class-dependent sampling limits population-CTR interpretations.

## Implemented system

- Shared feature encoding and native/numeric model bundles, without pickle.
- Bounded HTTP inference, admission control and explicit busy/timeout responses.
- Batched Kafka scoring, acknowledgement-before-commit ordering and replay tests.
- Optional idempotent SQLite collection, resource observation and trace audits.
- Frozen experiment configurations, all-candidate evaluation and paired analyses.

## Boundaries

Encoded inference timing, full-client HTTP completion and Kafka output
observation measure different boundaries. Their throughput or percentiles must
not be pooled. Capacity observations apply to their recorded model, executable,
input corpus, hardware and completion rule—not every configuration of the code.

The local broker uses replication factor one. This is not a production exchange,
replicated host/AZ deployment, distributed spend guarantee or causal revenue
experiment. A failed gate remains failed, and a published holdout cannot become
a new independent confirmation simply by rerunning it.

See the [research results](results/README.md) for the measured findings and
limitations, and the [documentation guide](README.md) for operating instructions.
