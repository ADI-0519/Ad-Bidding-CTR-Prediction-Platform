# Paired prefix HTTP study

**Protocol deviation: full isolation adherence was false.** During the active HTTP study, a helper agent ran one concurrent standard-library synthetic unittest invocation (**0.521 s tool wall; 0.259 s unittest-reported duration**) and lightweight Ruff checks of unrecorded duration. This occurred approximately several minutes after **22:00 UTC**; the exact time and affected cell(s) are unknown. Two other agents disclosed possible overlap: a synthetic policy check (0.215 s), metadata CHECK/Ruff (0.442 s; CHECK observed active output), a figure/metadata-equality pass (1.605 s near launch), and an initial figure generator (1.54 s; timing uncertain). These checks involved no real-model inference, load generation or HTTP requests; the confirmed unittest/Ruff activity did not read live study results. **Zero interference is not claimed.**

Execution closure and observed SLO outcomes remain factual observations, but this generation cannot support a qualified controlled speedup or causal model-size attribution. The checks cannot be identified as the cause of any observed overload. All eight planned cells are retained without selective exclusion or retry; paired effects are descriptive only.

**Status: failed or incomplete.** 6/8 cells attempted; 5 have valid local instrumentation/clean-cell receipts; 2 remain unstarted. Only **2 of four planned pairs** are fully instrumented and cleanly completed. Local receipt validity does not imply isolation adherence.

A conserved outcome is not the same as satisfying the frozen full-start/no-drop gate. In cell 6, **30,000 intended = 29,936 started + 64 dropped**, and all 29,936 starts completed; unfinished, unaccounted and invalid-clock counts were zero. It nevertheless failed the frozen no-drop gate and observed only **28,107/30,000 useful-timely requests (93.69%)**, with p99 **121.261 ms**. Both the failed outcome and the remaining unstarted cells are retained.

## Design

The fixed comparison is the 100-tree and 400-tree sigmoid-calibrated native prefixes. Each cell offered 500 single-candidate `/predict` requests/s for 60 seconds after 20 seconds of warm-up: 30,000 intended measured requests per cell, 240,000 planned across four paired blocks (AB, BA, BA, AB). The 64-row repeated feature corpus comes only from historical calibration partition 19; labels and fresh confirmation features were not sent.

One loopback Uvicorn process used two inference slots and a 100 ms server budget. The full-client deadline/request timeout was 100 ms; service attainment requires at least 99% of **intended** requests useful and timely, plus full-client p99 at most 100 ms. Source integrity and service attainment are separate outcomes. HTTP 503/504, transport failures and late responses remain failures; a SLO miss is not replaced.

The predeclared profile is [Spec 067](../specs/067-paired-prefix-http-study.md). Native numerical threads and Go runtime concurrency were set to one. Parent/source/server logical affinities were `[0,1]`/`[0]`/`[1]`. These are nonexclusive logical CPUs, possibly SMT siblings, on a shared host; they are not independent reserved physical cores or verified OS quotas.

## All planned cells

Latency percentiles below are taken directly from each raw k6 `http_client_ms` trend, not reconstructed from averages or pooled percentiles. Missing work or missing evidence stays unknown.

| Order | Pair | Trees | State | Started/completed | Useful/intended | p50 ms | p95 ms | p99 ms | SLO |
|---:|---:|---:|---|---|---|---:|---:|---:|---|
| 1 | 1 | 100 | valid | 30000/30000 | 29752/30000 | 3.517 | 5.302 | 12.542 | pass |
| 2 | 1 | 400 | valid | 30000/30000 | 29724/30000 | 3.556 | 6.503 | 43.208 | pass |
| 3 | 2 | 400 | valid | 30000/30000 | 29795/30000 | 3.514 | 5.277 | 12.394 | pass |
| 4 | 2 | 100 | valid | 30000/30000 | 29707/30000 | 3.521 | 5.527 | 35.227 | pass |
| 5 | 3 | 400 | valid | 30000/30000 | 29800/30000 | 3.518 | 5.018 | 12.187 | pass |
| 6 | 3 | 100 | failed or incomplete | 29936/29936 | 28107/30000 | 4.323 | 50.706 | 121.261 | miss |
| 7 | 4 | 100 | unstarted | unknown/unknown | unknown/30000 | unknown | unknown | unknown | unknown |
| 8 | 4 | 400 | unstarted | unknown/unknown | unknown/30000 | unknown | unknown | unknown | unknown |

### Retained error and source counters

| Order | Dropped | Unfinished | Unaccounted | 503 | 504 | Transport | Semantic | Late | Clock | Extra invocations |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0 | 0 | 0 | 242 | 0 | 3 | 242 | 6 | 0 | 1 |
| 2 | 0 | 0 | 0 | 253 | 0 | 21 | 253 | 23 | 0 | 1 |
| 3 | 0 | 0 | 0 | 198 | 0 | 7 | 198 | 7 | 0 | 1 |
| 4 | 0 | 0 | 0 | 237 | 0 | 47 | 237 | 56 | 0 | 1 |
| 5 | 0 | 0 | 0 | 200 | 0 | 0 | 200 | 0 | 0 | 2 |
| 6 | 64 | 0 | 0 | 704 | 0 | 1111 | 704 | 1130 | 0 | 1 |
| 7 | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown |
| 8 | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown |

All harness counters, including suppressed source invocations, are retained in the [machine-readable audit](prefix-http-study-v1.json). The frozen harness explicitly defines an un-emitted raw counter as zero; absent summaries/cells are not assigned zero.

## Paired descriptive comparison

Each row preserves a predeclared block. Available effects are **100-tree minus 400-tree**; negative differences indicate lower observed p99 for the smaller prefix, not an attributable model-size improvement. Only blocks with both cells locally instrumented and cleanly completed have descriptive effects; partial/unstarted blocks remain visible. These few blocks are not independent requests and do not establish a controlled speedup, equivalence or noninferiority.

| Pair | Both cells valid | p99 difference ms | p99 ratio (100/400) | Useful fraction difference |
|---:|---|---:|---:|---:|
| 1 | yes | -30.665 | 0.290 | 0.000933 |
| 2 | yes | 22.832 | 2.842 | -0.002933 |
| 3 | no | unknown | unknown | unknown |
| 4 | no | unknown | unknown | unknown |

Available paired p99 differences: n=2, median -3.917 ms, range [-30.665, 22.832] ms. This is a descriptive block summary, not a pooled request percentile or confidence interval.

## Resources and closure

CPU time is not aligned to the measured interval: server start-to-shutdown deltas include model startup, warm-up, measurement and shutdown. Parent/source deltas cover only their sampled interval. RSS maxima are maximum observations, not true peak memory or isolated model memory. One-second observations and any gaps/boundary classifications remain in the audit.

| Order | Resource samples | Server start-to-shutdown CPU s | Maximum sampled server RSS MiB | Source exit | Server exit | Clean unforced closure |
|---:|---:|---:|---:|---:|---:|---|
| 1 | 82 | 39.797 | 270.398 | 0 | 0 | yes |
| 2 | 82 | 41.266 | 272.086 | 0 | 0 | yes |
| 3 | 82 | 41.422 | 270.637 | 0 | 0 | yes |
| 4 | 82 | 39.812 | 272.855 | 0 | 0 | yes |
| 5 | 82 | 38.875 | 274.520 | 0 | 0 | yes |
| 6 | 82 | unknown | 295.113 | 99 | 15 | unknown/not clean |
| 7 | 0 | unknown | unknown | unknown | unknown | unknown/not clean |
| 8 | 0 | unknown | unknown | unknown | unknown | unknown/not clean |

Final parent-mask restoration verified: **True**. Final driver completion: **False**. Missing final receipts do not imply clean shutdown. k6 threshold exit 99 is recorded separately from source accounting and can accompany a valid SLO miss.

All six attempted source/server stop receipts report their owned actual and launcher identities no longer live. This records post-cleanup closure, not necessarily graceful shutdown. The sixth server required forced cleanup after the fixed **12-second** graceful-stop bound; its exit was **15**, and its final CLI-completion/CPU sample is unavailable. That missing sample is not evidence of a remaining live actor. The original parent affinity was restored, and no retry or replacement generation was run.

## Audit and limits

The following failures or unknowns are retained; no replacement cells were run. A fully conserved dropped-arrival outcome can still fail the stricter frozen full-start/no-drop gate; it is not relabelled missing data:

- driver retained primary failure: {'error': 'first integrity/closure failure; no replacement cells', 'type': 'RuntimeError'}
- overall invocation missing or failed
- Cell 6: missing server completion; fixed full-start/no-drop/valid-clock gate failed; inspect retained counters for conservation; runner rejected cell integrity/closure; source/server stop is not proven clean and unforced

Full-client timing begins inside the actual k6 JavaScript iteration before request construction and ends after response validation. It includes local serialization, HTTP and validation, but excludes pre-iteration scheduling lag; source-accounting counters expose missing/dropped arrivals instead. Finished error attempts remain in the latency population.

This is one co-located loopback open-loop offered point with short repeated windows. It does **not** establish maximum capacity, sustained-hour performance, production/exchange behavior, a full serving frontier, cost neutrality, or a fix for the separate intermittent Kafka audit-writer stall. The repeated 64 feature rows are a systems fixture, not independent quality observations.

The separate [model-size quality and encoded-compute study](MODEL_SIZE_FRONTIER.md) has a different completion boundary. Do not substitute its encoded timings for HTTP outcomes or its held-out records for this fixed historical feature corpus.

Original logical-plan SHA-256: `e609b67a10e4a108f92d4b86ab9c3a792c807810725138fbd884b106bce371bb`. The [JSON audit](prefix-http-study-v1.json) retains all eight cells, exact receipt seals, source/bundle fingerprints, counters, process identities, stop receipts, restoration and per-block effects. This reporter reads bounded receipts only: it does not reopen raw records, refit, rescore, retry or run load.
