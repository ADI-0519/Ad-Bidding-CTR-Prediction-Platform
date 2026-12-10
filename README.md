# Ad Bidding & CTR Prediction Platform

A reproducible study of **CTR calibration and CPU inference cost**, backed by a
**Kafka, XGBoost, logistic regression and FastAPI** serving platform with bounded
inference and simulated value-based bidding.

## Results at a glance

| Experiment | Observed result | Scope |
|---|---|---|
| Fixed-parent model-size study | **300,000 new confirmation records**, nine estimators, expanded five-setting LR search; 100-tree sigmoid log loss **0.131056**, versus **0.130132** for 400 trees | Smaller-model primary loss increase **0.000923**; paired encoded-CPU ratios did **not** establish a saving. One frozen trajectory, not independently optimized tree budgets. [All quality/cost results](docs/results/MODEL_SIZE_FRONTIER.md). |
| Frozen-base recalibration study | **500,000 fresh records**, six matched-budget fits, seven candidates; preselected pooled beta confirmation log loss **0.137078**, versus raw **0.137124** on 300,000 untouched records | Small primary improvement with a conditional six-shard interval; selected Brier worsened slightly, and historical/recent alternatives had lower test loss. [All results and limitations](docs/results/CALIBRATION_STUDY.md). |
| Matched model-size inference component | Nine fixed estimators, five blocks at batches one/64; **180,000 measured calls** | Primary paired 100/400 CPU ratios: medians **1.000 / 1.015**, with wide block variation. Encoded API only, excluding transforms, transport and deadlines. [Complete measurements](docs/results/MODEL_SIZE_FRONTIER.md). |
| Selected-model formal study | Three control-valid W4 runs each scored **1.5 million measured requests** at 2,500 offered/s, with **58.41–64.62 ms p99** | The campaign was interrupted after 16 closed cases and includes integrity failures. Fifteen available recounts match; **no qualified full-study optimisation gain** is claimed. [Interrupted study and postmortem](docs/results/SELECTED_MODEL_ABLATION.md). |
| Fixed-prefix HTTP attempt | Five cells met their instrumented accounting/SLO gates at 500/s; the sixth had **64 dropped arrivals**, **93.69%** useful-timely outcomes and **121.261 ms p99** | Campaign stopped with two cells unstarted and forced server cleanup. Concurrent metadata-check deviations are disclosed; **no completed isolated serving comparison**. [All attempted/unstarted cells](docs/results/PREFIX_HTTP_STUDY.md). |

Earlier results remain separate: the [800k-record baseline evaluation](docs/results/EXPANDED_ML.md),
[original 25-tree ten-minute Kafka reference](docs/results/NATIVE_REFERENCE.md),
[400-tree two-minute diagnostic](docs/specs/058-instrumented-coupled-pipeline-diagnostic.md)
and [calibration-only cost component](docs/results/CALIBRATION_STUDY.md). These have
distinct executable checkpoints and completion boundaries; results are not pooled.

Latest correctness validation: **809 tests, 90.66% combined line/branch coverage**,
including all nine real-Kafka tests. The serving reports retain their separate
historical executable checkpoints. Tests establish behaviour, not throughput.
The [runtime-hardening report](docs/results/RUNTIME_HARDENING.md) records the
closure/placement fixes, probe overhead, interrupted execution and a later audit
writer timeout. Fault-time stack diagnostics do not fix or identify that stall;
no complete new confirmation or qualified optimisation gain is claimed.

The [calibration research extension](docs/results/CALIBRATION_STUDY.md) is now
implemented and evaluated, with separate fit/selection/one-shot confirmation
stages and shared numeric map deployment. The
[fixed-parent model-size extension](docs/results/MODEL_SIZE_FRONTIER.md) now adds
a wider LR search, actual saved tree prefixes and a fresh one-shot comparison.
Independently optimizing each tree budget and completing a sustained paired
serving campaign remain separate work; encoded cost does not certify throughput.

The native reference uses prepared replay, queued audit capture, an
[owned observer process](docs/RESOURCE_OBSERVER.md) and an explicit
[500 microsecond polling tail](docs/results/NATIVE_POLL_TAIL.md). That tail can
occupy roughly one source CPU core. Source/observer and workers use separate
four-logical-CPU allowances, not exclusive reservations; native quota/ancestor-job
limits remain unverified. The Docker Desktop broker is RF=1 with a two-CPU quota.
This is a measured operating point, **not maximum capacity**, synchronous HTTP
bidding throughput, SQLite persistence throughput or production resilience.

The [selected-model study protocol](docs/specs/048-selected-model-paired-study.md)
separates model qualification from paired batching/vectorisation/parallelism
experiments. Its [formal configuration](configs/kafka-selected400-paired-study.json)
and [prospective freeze](docs/results/selected-model-protocol-freeze.json) retain
the control-valid but all-expired B8 comparator. The
[interrupted formal report](docs/results/SELECTED_MODEL_ABLATION.md) retains every
failed, partial and unstarted slot; its paired summaries are descriptive, not
qualified causal effects. No new fitting or held-out evaluation is part of these systems experiments. The
[native-runner guide](docs/NATIVE_STUDY.md) uses the same study harness with a
single reusable launcher, frozen environment binding and owned affinity restoration.

## Implementation and retained evidence

Pinned real-data acquisition, chronological audits, baseline training/calibration,
versioned bundles and shared feature transforms feed FastAPI prediction/simulated
bidding and batched Kafka workers. The project includes original-deadline/result
accounting, a durable SQLite collector, process supervision, resource monitoring,
block-randomized studies and an independent trace auditor.

Earlier failures remain available; they are not pooled into the successful run:

- [Original repeated study and failed soak](docs/results/KAFKA_STUDY.md),
  [failure attribution](docs/results/FAILURE_ATTRIBUTION.md), and
  [instrumented source-control failures](docs/results/INSTRUMENTED_DIAGNOSTIC.md).
- [Linux reference](docs/LINUX_REFERENCE.md) and its
  [failed timed pilot](docs/results/LINUX_REFERENCE_PILOT.md); functional preflight
  and cross-platform prediction parity did not establish timed capacity.
- [Prepared-source component evidence](docs/results/SOURCE_ENCODING.md),
  [failed prepared/split pipeline](docs/results/PREPARED_SOURCE_DIAGNOSTIC.md),
  [readiness-latched diagnostic](docs/results/LATCHED_SOURCE_DIAGNOSTIC.md) and
  [capture/native attribution](docs/results/CAPTURE_ATTRIBUTION.md).
- [Observer pilot](docs/results/PROCESS_MONITOR_PILOT.md) and the subsequent
  [source-invalid reference/queued follow-up](docs/results/PROCESS_MONITOR_REFERENCE.md).
- [Separate HTTP exploration](docs/results/HTTP_EXPLORATORY.md) and
  [failed queued-capture variants](docs/results/QUEUED_CAPTURE_FAILURES.md).

No clear ML superiority, 12% reliability gain, real exchange integration,
distributed budget guarantee or commercial uplift is claimed.

## Architecture

```text
Pinned Criteo shards -> canonical records + provenance -> chronological audit
    -> fit / tune / calibrate / test -> native + numeric model bundle
    -> shared feature transform and inference
        -> CLI predictions
        -> FastAPI /predict and /bid (one bounded executor/admission pool)
        -> Kafka requests -> batched scoring workers -> Kafka results
            -> benchmark observation / optional durable SQLite collector
```

Both serving paths use the same bundle and feature transform. Kafka scoring is asynchronous; its output-observation throughput is not synchronous HTTP bidding capacity or SQLite write throughput.

## Quickstart

Requires Python 3.12 and uv. Dependency versions are locked in [uv.lock](uv.lock). Commands below run from the repository root.

```shell
uv --system-certs sync --locked --group dev
uv run --no-sync pytest -q
```

Download a bounded real-data pilot (about **180 MiB** of four official Criteo Parquet shards, then 10,000 selected rows per day):

```shell
uv run --no-sync ctr-platform acquire --output data/criteo-pilot --rows-per-day 10000
uv run --no-sync ctr-platform audit --data data/criteo-pilot/records.jsonl --splits configs/criteo-pilot-splits.json --output artifacts/criteo-audit.json
uv run --no-sync ctr-platform train --data data/criteo-pilot/records.jsonl --splits configs/criteo-pilot-splits.json --output artifacts/criteo-model
uv run --no-sync ctr-platform predict --bundle artifacts/criteo-model --input examples/features.json
uv run --no-sync ctr-platform serve --bundle artifacts/criteo-model --port 8000
```

Browse `http://127.0.0.1:8000/docs` for the API. Use a new output path for a new experiment; training/audit commands refuse to overwrite existing results. Acquisition reuses a completed generation only after verifying configuration and checksums. Downloaded data/models are ignored by Git.

The official source data is **CC-BY-NC-SA-4.0**, separate from this repository's code. Source revision, shard hashes, selection rule and limitations are captured in provenance. This convenience pilot is day-separated, not a representative full-dataset evaluation; actual within-day arrival timing is unknown.

## Kafka streaming

Follow the [streaming guide](docs/STREAMING.md) for the pinned local broker, manual worker/replay/collector commands, supervised experiments and study plots. The local broker is RF=1: it demonstrates replay and process-failure handling, not replicated host/AZ resilience.

For a short supervised smoke run after broker startup and model training:

```shell
uv run --no-sync ctr-platform experiment --data data/criteo-pilot/records.jsonl --bundle artifacts/criteo-model --output artifacts/kafka-smoke-001 --workers 2 --batch-size 64 --rate 500 --measure-seconds 10
```

Here `500` is the requested source rate, not an achieved result. The harness starts separate workers, checks actual scoring PIDs/readiness, records CPU/RSS/lag and retains exact source/result audit data. `claim_valid` concerns evidence integrity and controls; it is not a statement that a latency/throughput target passed.

New runs additionally require faithful constant-rate source starts, complete fresh
lag queries and structurally valid worker diagnostics. See the
[prospective control contract](docs/specs/024-arrival-and-observer-controls.md).
The [diagnostic profile](configs/kafka-diagnostic-study.json) has 120 s warm-up,
120 s measurement and 15 s drain at 2,500/s. Run the longer
[reference profile](configs/kafka-reference-study.json) only after its controls
and the unchanged 99% / 250 ms SLO pass; a diagnostic offered point is not peak capacity.

## API

- `GET /health`: readiness and loaded bundle ID.
- `POST /predict`: one to 256 feature dictionaries; returns ordered CTR probabilities and prediction count.
- `POST /bid`: one feature dictionary, assumed click value, CPM cap and floor; returns CTR and a simulated USD bid/no-bid.

Example prediction:

```json
{
  "request_id": "example-1",
  "features": [{"I1": 1.0, "C1": "example-category"}]
}
```

Example simulated bid:

```json
{
  "request_id": "example-bid",
  "features": {"I1": 1.0, "C1": "example-category"},
  "value_per_click_micros": 1000000,
  "max_bid_cpm_micros": 5000000,
  "floor_cpm_micros": 1000000,
  "currency": "USD"
}
```

Missing declared fields use explicit missing indicators. Unknown fields, type drift, booleans and non-finite values fail validation. The tiny synthetic examples are not representative traffic or auction observations.

Each process loads/warms once. Saturation returns 503; local inference-budget expiry returns 504. Timed-out native work retains its capacity slot until it actually finishes. The server budget excludes parsing/network/response-delivery time and is **not** a client-observed latency SLO. The current API is a local research service, not an authenticated Internet-facing production deployment.

## Evidence and development

The first 40,000-record pilot found LR ahead of XGBoost on held-out log loss. Both results are retained: no test-driven search for a favourable percentage. See the [pilot report](docs/results/CRITEO_PILOT.md) for actual values and boundaries.

The [expanded evaluation](docs/results/EXPANDED_ML.md) supersedes that convenience
pilot for the declared larger sample, not for serving capacity. Its immutable
protocol, selection seals, all candidate outcomes, per-day/shard metrics and
paired conditional uncertainty are published alongside the figures.

- [Development progress](docs/DEVELOPMENT.md) and [spec-driven workflow](CONTRIBUTING.md).
- [Streaming operations and evidence boundaries](docs/STREAMING.md).
- [Streaming results, failed controls and reproducibility](docs/results/KAFKA_STUDY.md), with [machine-readable evidence](docs/results/KAFKA_STUDY.json).
- [Failure-cohort attribution](docs/results/FAILURE_ATTRIBUTION.md), [HTTP protocol](docs/HTTP_BENCHMARK.md) and [bounded held-out ML plan](docs/ML_FOLLOWUP.md).
- [Specifications](docs/specs/001-result-accounting.md): explicit contracts before implementation, with acceptance tests and review.
- [Research plan](docs/RESEARCH_PLAN.md), [benchmark protocol](docs/BENCHMARK_PROTOCOL.md), and [primary-source register](docs/RESEARCH_SOURCES.md).
- [Programme/portfolio fit](docs/ADMISSIONS_FIT.md): scope alongside the existing KCL AI portfolio, for Imperial Computing AI/ML and UCL ML.

No broker intake, synthetic test throughput or functional API check is presented as measured XGBoost requests per second. Real auction revenue and causal business uplift are outside the current evidence.
