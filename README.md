# Ad Bidding & CTR Prediction Platform

A reproducible study of **click-through-rate prediction quality, inference cost
and deadline-bounded serving**. XGBoost and logistic regression share one feature
pipeline; FastAPI serves synchronous predictions and simulated bids, while Kafka
workers score replayed events in batches.

## Main findings

| Study | Measured result | Interpretation |
|---|---|---|
| [Budget-specific model selection](docs/results/BUDGET_SELECTION_STUDY.md) | 12 training trajectories, 48 tuning candidates and 300,000 fresh confirmation records. Calibrated 100/400-tree log loss: **0.138033 / 0.137257**; paired CPU-ratio medians: **0.789 / 0.893** at batches one/64. | The smaller model had **0.565% higher loss** with lower observed component CPU cost. Fixed-grid selection, six-shard conditional uncertainty and five cost blocks do not establish equivalent quality or globally optimal models. |
| [Matched Linux HTTP deployment](docs/results/LINUX_BUDGET_HTTP.md) | Both models passed eight paired cells at **500 requests/s**. A separate 400-tree ten-minute soak completed **300,000 requests**, **99.7063% useful-timely**, **8.613 ms p99**, with zero dropped or unaccounted requests. | One CPU ceiling, 2 GiB, eight slots and a shared-host Windows generator; **100 ms / 99%** client SLO. Busy, transport and late outcomes remain counted. This is an operating point, not maximum capacity. |
| [Historical 400-tree Kafka runs](docs/results/SELECTED_MODEL_ABLATION.md) | Three control-valid runs each scored **1.5 million measured requests** at **2,500 offered/s**, with **58.41–64.62 ms p99**. | Different original model/checkpoint and output-observation boundary. The factorial campaign was interrupted: no completed optimisation gain or new-budget-model Kafka capacity is inferred. |

Encoded inference, HTTP response completion and Kafka output observation are
different measurement boundaries; their results are not pooled. The
[results index](docs/results/README.md) includes earlier studies, failed controls
and unstarted work. A later [Linux Kafka clock preflight](docs/results/LINUX_KAFKA_CLOCK_GATE.md)
observed anomalies and blocked new load; it does not invalidate the separate
monotonic-clock HTTP observations.

## Architecture

```text
Pinned Criteo shards -> canonical records + provenance -> source-partition audit
    -> fit / tune / calibrate / confirm -> native + numeric model bundle
    -> shared feature transform and inference
        -> FastAPI /predict and /bid -> bounded admission + inference
        -> Kafka requests -> batched scoring workers -> Kafka results
            -> benchmark observation / optional durable SQLite collector
```

The implementation includes immutable model identities, output-before-input-commit
ordering, replay/fault tests, process supervision, resource observation and an
independent trace auditor. Bidding is a simulated value-based policy, not an
exchange integration. The local Kafka broker has replication factor one; it
does not demonstrate replicated host/AZ resilience or commercial revenue uplift.
See [project scope](docs/SCOPE.md) for the research questions and boundaries.

## Quickstart

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/). Run from the repository
root; dependency versions are pinned in [uv.lock](uv.lock).

```shell
uv --system-certs sync --locked --group dev --group research
uv run --no-sync pytest -m "not kafka" -q
```

Download a bounded pilot: about **180 MiB** of four official Criteo Parquet
shards, then 10,000 selected records per source partition.

```shell
uv run --no-sync ctr-platform acquire --output data/criteo-pilot --rows-per-day 10000
uv run --no-sync ctr-platform audit --data data/criteo-pilot/records.jsonl --splits configs/criteo-pilot-splits.json --output artifacts/criteo-audit.json
uv run --no-sync ctr-platform train --data data/criteo-pilot/records.jsonl --splits configs/criteo-pilot-splits.json --output artifacts/criteo-model
uv run --no-sync ctr-platform predict --bundle artifacts/criteo-model --input examples/features.json
uv run --no-sync ctr-platform serve --bundle artifacts/criteo-model --port 8000
```

Open `http://127.0.0.1:8000/docs` for the API. The [API guide](docs/API.md)
describes request formats, validation, admission and timeout semantics.
Training and audit commands refuse to overwrite results; use fresh output paths.
Acquisition reuses a completed generation only after verifying its configuration
and checksums. Downloaded data, model bundles and raw run artifacts are Git-ignored.

The source data is **CC-BY-NC-SA-4.0**, separate from the repository's code.
Acquisition retains source revision, shard hashes and selection provenance.
This pilot is not representative of the full dataset; release partition labels
do not independently establish original timestamps or within-partition arrivals.
The larger studies report their own disjoint selection and confirmation roles.

## Kafka workflow

Follow the [streaming guide](docs/STREAMING.md) to start the pinned local broker
and run workers, replay or the optional durable collector. After broker startup
and the model quickstart, a short supervised example is:

```shell
uv run --no-sync ctr-platform experiment --data data/criteo-pilot/records.jsonl --bundle artifacts/criteo-model --output artifacts/kafka-smoke-001 --workers 2 --batch-size 64 --rate 500 --measure-seconds 10
```

Here 500 is the **requested** source rate. The harness retains actual starts,
result identities, deadlines and resource observations. `claim_valid` records
evidence/control validity, not whether a throughput or latency target passed.

## Read further

- [Documentation guide](docs/README.md): results, operations and historical plans.
- [Results index](docs/results/README.md): scientific comparisons and diagnostic history.
- [Specifications](docs/specs/README.md): contracts grouped by subsystem.
- [Contributing](CONTRIBUTING.md): focused tests, real-Kafka checks and review workflow.

The last published full local checkpoint passed **879 tests**, including nine
real-Kafka cases, with **90.36% combined line/branch coverage**. Reports retain
their own executable checkpoints. Tests verify behaviour; they do not measure
capacity or establish research novelty.
