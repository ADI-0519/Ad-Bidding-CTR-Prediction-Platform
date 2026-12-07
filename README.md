# Ad Bidding & CTR Prediction Platform

A reproducible CPU CTR modelling and serving project using **Kafka, XGBoost, logistic regression and FastAPI**, with bounded inference and simulated value-based bidding.

**Expanded ML evaluation completed:** 800k sampled records, 15 development trials
and one 300k-record future test. LR/raw/calibrated XGBoost log loss was
**0.131414 / 0.131058 / 0.131073**; conditional shard intervals include zero and
calibration effects vary by day. See the [full empirical report](docs/results/EXPANDED_ML.md).
Current validation: **512 tests + 703 subtests, 90.08% coverage** (Windows, including real Kafka). No clear
superiority, 12% reliability gain or new-model throughput is claimed.

**Implemented:** pinned real-data acquisition, chronological audit, baseline training/calibration, versioned inference bundles, prediction/bidding APIs, batched Kafka workers, deadline/result accounting, a durable SQLite result collector, process/resource supervision, repeated-study analysis and automated tests.

The [Linux reference deployment](docs/LINUX_REFERENCE.md) adds pinned execution,
native-volume trace storage, every-thread CPU-placement verification and frozen
broker/environment controls. Actual preflight and cross-platform prediction
parity passed, but the [timed pilot failed](docs/results/LINUX_REFERENCE_PILOT.md)
source, clock and worker controls. The long reference and optimisation study were
not advanced; observed sent-cohort success is not capacity certification.

**Latest source work:** the [clock doctor](docs/CLOCK_DIAGNOSTIC.md) records bounded,
resolution-aware clock evidence without loading model/Kafka libraries. Opt-in
prepared replay preserves exact wire bytes and original deadlines with a bounded
feature cache. A [five-pair component comparison](docs/results/SOURCE_ENCODING.md)
measured lower encoding CPU, but the separate [prepared/split pipeline diagnostic](docs/results/PREPARED_SOURCE_DIAGNOSTIC.md)
failed source, delivery, monitoring and SLO controls. This is not an end-to-end
throughput improvement or a completed sustained-capacity certificate.

The subsequent [readiness-latched diagnostic](docs/results/LATCHED_SOURCE_DIAGNOSTIC.md)
sent, acknowledged and scored all 300,000 measured requests within deadline
(p99 60.52 ms), but remained control-invalid on ten-millisecond source bursts.
[Capture/native attribution](docs/results/CAPTURE_ATTRIBUTION.md) separates
component measurements from causal claims; every remaining long source gap
overlapped process-stat sampling, motivating monitoring isolation rather than
weaker gates.

An opt-in [owned observer process](docs/RESOURCE_OBSERVER.md) preserves full
monitoring within the source CPU allowance. Its [120-second pilot](docs/results/PROCESS_MONITOR_PILOT.md)
passed all input/accounting/monitoring/SLO controls. The subsequent
[600-second reference and queued follow-up](docs/results/PROCESS_MONITOR_REFERENCE.md)
still failed source controls despite meeting the sent-cohort deadline SLO;
neither is presented as sustained certification.

**Evidence status:** all twenty comparison trials and a ten-minute, 1.5-million-request run are complete. The latter observed **2,305.89 timely predictions/s**, but **92.237% deadline success and 305.48 ms scored-result p99 failed the declared 99% / 250 ms SLO**; monitoring also recorded timeouts. This is not clean capacity certification. See the [full streaming report](docs/results/KAFKA_STUDY.md). No 12% reliability gain, real exchange integration, distributed budget guarantee or commercial uplift is claimed.

**Current increment:** [exact-integer failure attribution](docs/results/FAILURE_ATTRIBUTION.md),
optional batch/model/native-client telemetry, prospective source arrival-fidelity
gates and a fresh bounded lag observer. A separate [HTTP open-loop harness](docs/HTTP_BENCHMARK.md)
checks single-candidate responses against offline predictions under the existing
100 ms client budget. The [larger ML comparison](docs/ML_FOLLOWUP.md) is predeclared,
now executed offline; historical serving results remain tied to the original 25-tree bundle.

**Previous streaming checkpoint:** 321 tests plus 484 subtests passed (90.35% combined coverage),
with real Kafka faults and a separate locked-checkout smoke. The
[instrumented streaming diagnostics](docs/results/INSTRUMENTED_DIAGNOSTIC.md)
meet service deadlines on their sent cohorts but fail source-fidelity controls.
The [HTTP sweep](docs/results/HTTP_EXPLORATORY.md) and
[failed experimental capture variants](docs/results/QUEUED_CAPTURE_FAILURES.md)
are retained without capacity claims. Shared foreground audit capture remains default.

The [instrumented diagnostic](docs/results/INSTRUMENTED_DIAGNOSTIC.md) scored all
299,999 sent measured events on time (p99 62.99 ms), but remains **control-invalid**:
one missed source start and catch-up bursts failed the new fidelity gates.
It is not a sustained-capacity certificate or a controlled speedup over the older soak.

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
