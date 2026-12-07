# Selected-model serving qualification and bounded feasibility

**Closed evidence: Stage A, fixed Stage B, failed B1 and all-expired B8.** Stage A qualified the frozen **400-tree calibrated XGBoost** bundle for its declared finite pilot. The fixed B64 feasibility cases passed their controls and declared SLO. B1 was **control-ineligible** because accepted measured work remained unresolved after the original drain. B8 was the first **control-eligible** transport candidate, but **failed the SLO: all 50,000 measured inputs expired**. Root accepted **T=8 by the predeclared control-only rule**; B16 was not run. A separate prospective formal declaration is frozen; formal blocks/effects are not reported here.

These are qualification/feasibility observations, **not paired speedups, a ten-minute selected-model reference, maximum capacity or new model-quality evidence**. Machine-readable metrics, complete bounded certificates/audits, CPU endpoints, provenance and archive inventory are in [selected-model-systems.json](selected-model-systems.json). Ignored artifact paths inside that JSON identify the retained **local archive**, not public downloads.

## Frozen policy and controls

The predeclared [Spec 048](../specs/048-selected-model-paired-study.md) governs the [Stage A declaration](../../configs/kafka-selected400-qualification.json), [fixed Stage B declaration](../../configs/kafka-selected400-feasibility-fixed.json), [B1 declaration](../../configs/kafka-selected400-feasibility-b1.json) and [B8 declaration](../../configs/kafka-selected400-feasibility-b8.json). Executable controls were committed as `7bcbd4ee3d6d84d5c2d43ab6e2d8b43e2a3d3556`. The closed certificates retain the pre-A/B 114-file freeze; the final A/B freeze check found no changed, added or removed frozen files. All five runs observed source-tree SHA256 `eb24eba57dcefec4f7b5248d7b0a8ffab5c0bd3b20368157908b376aa87b6c7c`; the JSON retains all 37 runtime source/lock hashes.

Every run used 2,500 planned starts/s, 120 s warm-up, the original 250 ms TTL and 15 s drain, 5 ms consumer wait, one native inference thread, prepared source encoding, process resource monitoring and queued audit capture with 1 MiB stream buffers. The source polling tail was 500,000 ns at 400,000 ns nominal interarrivals; its substantial CPU cost is charged to the source allowance. Stage A measured 120 s; each visited Stage B case measured 20 s. A's W4/vectorized/B64 qualification is reused, not rerun as a shorter feasibility observation.

The exact selected bundle identity is `5e364e27365a19ffee10461df33066615a399369845fe62bfde42f169161681b`; XGBoost model SHA256 is `3b59bfc1080957e1c70228d3b9a17f3fac5a3c58e89a678bcaec2f6b9e5a93fd`. Serving uses the existing calibrated worker default, `sigmoid(0.9748222231864929 * raw_margin - 0.02146497741341591)`, not raw XGBoost or LR. Previously sealed [ML identity evidence](ml-expanded-v1/execution.json) supplies the bundle-file/selection hashes; no fitting, recalibration, held-out evaluation or model/data rehash was performed to prepare this report.

The replay source remains 40,000 rows, SHA256 `9398361a3454c19852515b5c8e605f02bf0c28eeaf026bb5cd0a70ff0a511d6e`. Total occurrence repeat factors including warm-up were 15 for A and 8.75 for each 20-second case. Repetition is not new independent impressions, auctions or ML evidence.

## Closed run outcomes

| Metric | A: b64-vector-w4 | B: b64-vector-w1 | B: b64-scalar-w1 | Ladder: b1-scalar-w1 | Ladder: b8-scalar-w1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Measurement seconds | 120 | 20 | 20 | 20 | 20 |
| Scheduled / sent / input ACK | 300,000 each | 50,000 each | 50,000 each | 50,000 each | 50,000 each |
| Scored / timely | 300,000 / 300,000 | 50,000 / 50,000 | 50,000 / 49,996 | 0 / 0 | 0 / 0 |
| Late scored / expired | 0 / 0 | 0 / 0 | 4 / 0 | 0 / 0 | 0 / **50,000** |
| Unresolved acknowledged measured IDs | 0 | 0 | 0 | **50,000** | 0 |
| Cohort deadline success / workload fulfilment | 100% | 100% | 99.992% | 0% | 0% |
| Scored-result collector p99 | 61.4891 ms | 55.2510 ms | 209.7605 ms | **missing: no scored outcomes** | **missing: no scored outcomes** |
| In-window timely completions | 299,977 | 49,971 | 49,879 | 0 | 0 |
| In-window timely goodput | 2,499.8083/s | 2,498.5500/s | 2,493.9500/s | 0/s | 0/s |
| Control-eligible | Yes | Yes | Yes | **No** | **Yes** |
| Declared ≥99% / ≤250 ms SLO met | Yes | Yes | Yes | No; p99 unavailable | **No; all expired, p99 unavailable** |
| Complete resource / lag samples | 265 / 265 | 161 / 161 | 160 / 160 | 159 / 159 | 161 / 161 |
| Source lateness p99 / maximum | 0.2992 / 4.0578 ms | 0.3487 / 1.2180 ms | 0.7304 / 2.2600 ms | 0.0663 / 1.1760 ms | 0.1668 / 0.5067 ms |
| Peak 10 ms starts, limit 51 | 34 | 28 | 29 | 25 | 25 |
| Peak 100 ms starts, limit 314 | 253 | 251 | 254 | 250 | 250 |

All five passed the unchanged source-arrival gates: exact schedule counts, no early/out-of-window/unsent occurrences, lateness p99 and burst bounds. Unsent, enqueue/producer errors, invalid outcomes, duplicate scores and mixed/foreign outcomes were zero. A and fixed B additionally had valid delivery accounting, no missing/unknown ACKs and complete scored outcomes. Scalar W1's four late scores are retained, not rounded away or treated as control failures. B8 had valid delivery accounting because its accepted measured work had complete expiry outcomes, **not because predictions completed**.

**B1 is a retained negative result.** Its source/monitoring/worker diagnostics were clean, but `claim_valid` and delivery accounting were false: all 50,000 accepted measured occurrences lacked observed outcomes by the unchanged 15-second drain. They are unresolved, **not expired**. The independent Node auditor matched that failure; an audit `OK` is not a qualification pass. No B1 retry, drain extension or offered-rate change was used. Its lower measured worker CPU does not represent an efficiency gain while no measured work completed.

**B8 is a control pass and a serving-SLO failure.** All 50,000 measured accepted inputs expired; scored/timely predictions were zero, p99 was undefined/null and no acknowledged inputs remained unresolved. The independent audit matched these outcomes with all original measurement controls intact. This is **not a valid serving point at the offered load**. Its CPU cost reflects expiry/transport processing, not inference efficiency; it is retained as the first control-eligible comparator under the prospective rule, not selected for a favourable SLO or effect.

B8's 20 complete in-window lag samples started at 14,126, ended at 14,063 and reached 14,949; the descriptive fitted slope was +18.6068 records/s. Those endpoints and the fitted slope summarize this short observed interval. They do not establish linear backlog growth, predict a future failure time or justify extrapolation.

Cohort percentages include observations through bounded drain. They are not substituted for the separate half-open-window goodput above. Scalar W1 had 49,883 total in-window scored completions but only 49,879 timely ones. Per-run p99s describe scored outcomes, not expired or unresolved occurrences; absent p99 is not imputed as zero. Record-weighted realized batch support and transform/inference timing populations are preserved in the JSON; consume caps are not promises of realized scoring batch size.

## CPU cost and actual observed coverage

The following are cumulative process CPU deltas between the first and last complete samples **strictly inside** measurement. There is no interpolation to missing boundaries. Every sampled process PID and each nondecreasing cumulative counter were checked. The JSON retains exact endpoint timestamps, gaps, coverage, each worker's CPU/RSS and separate whole-sampled-run costs; whole-run intervals include setup/warm-up/drain/postprocessing and are not labelled pure measurement.

| Run | Covered / intended seconds | Coverage | Source CPU s | Observer CPU s | All workers CPU s | Source + observer mean cores | Workers mean cores |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A: b64-vector-w4 | 119.347371 / 120 | 99.4561% | 158.359375 | 2.953125 | 110.609375 | 1.3516 | 0.9268 |
| B: b64-vector-w1 | 19.140794 / 20 | 95.7040% | 24.375000 | 0.234375 | 11.906250 | 1.2857 | 0.6220 |
| B: b64-scalar-w1 | 18.131556 / 20 | 90.6578% | 23.250000 | 0.281250 | 17.921875 | 1.2978 | 0.9884 |
| Failed B1: b1-scalar-w1 | 19.126104 / 20 | 95.6305% | 25.109375 | 0.281250 | 4.765625 | 1.3275 | 0.2492 |
| All-expired B8: b8-scalar-w1 | 19.137441 / 20 | 95.6872% | 25.359375 | 0.281250 | 9.812500 | 1.3398 | 0.5127 |

Source/collector/capture share one source process. Its separate observer shares the **same** `[8,10,12,14]` four-logical-CPU allowance; it is not an added core budget. All workers share `[0,2,4,6]`, including W4; that allowance is not multiplied by worker count. Mean cores are CPU seconds divided by the **observed interval**, not reserved physical cores, CPU per request or pure model cost. RSS maxima are sampled observations; summed worker RSS can double-count shared pages. These isolated feasibility observations are not paired CPU effects.

## Capture conservation, audit and cleanup

| Whole capture, including warm-up/drain | A: vector W4 | Fixed vector W1 | Fixed scalar W1 | Failed B1 | All-expired B8 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Accepted = written records | 1,800,000 | 1,050,000 | 1,050,000 | 787,872 | 1,050,000 |
| Accepted = written bytes | 835,873,480 | 487,780,468 | 486,812,340 | 271,830,048 | 484,118,360 |
| Peak pending records / bytes | 278 / 152,438 | 144 / 60,012 | 153 / 64,073 | 63 / 50,778 | 312 / 147,789 |
| Independent trace lines / unique IDs including warm-up | 1,800,000 / 600,000 | 1,050,000 / 350,000 | 1,050,000 / 350,000 | 787,872 / 350,000 | 1,050,000 / 350,000 |

All capture queues conserved records/bytes and drained with zero rejected/final pending records or bytes and no live writer. Limits stayed 8,192 pending records / 8 MiB; they were not enlarged. Capture completeness does not resolve B1's missing service outcomes.

Every worker actually exited with code zero, observers stopped without forced termination, native/owner affinity restoration succeeded, exact study topics were deleted, and each owned broker stopped with its volume retained. No monitor or operator cleanup errors were recorded. A/fixed-B/B8 independent audits are embedded fully in the public JSON. B1's audit is 4,803,176 bytes, above this report's 4 MiB read/hash bound: its bounded sealed certificate/operator recount and provided hash are retained with that limitation explicitly labelled. No large trace was opened or hashed for this report. The Node auditor covers safe-integer monotonic identity/accounting; it does not establish epoch-nanosecond equality, monitor health, authenticity or capacity certification.

## Environment, closed transport decision and pending formal study

Each native launch captured/bound its own format-2 ledger before study creation and preserved its exact bytes. Actual Linux-guest broker readouts were cpuset `0-31`, CPU max `200000 100000`, memory max `2147483648` bytes, using `apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f`. The Windows host reported 32 logical / 16 physical CPUs and 66,189,336,576 RAM bytes. Native CPU/memory quota and ancestor/job limits remain **null / unverified**, not unlimited. Masks do not prove idle/exclusive cores; Linux-guest CPU IDs cannot be summed with Windows IDs into a dedicated physical-core budget.

The transport ladder was **B1 → B8 → B16**, selecting the first case with complete source/accounting/monitoring/worker/provenance evidence, **never by SLO attainment or favourable effect size**. B1 was visited once and ineligible. B8 was visited once and eligible despite its all-expired SLO failure, so **T=8** is accepted; **B16 was unvisited/not run** because the rule stops at the first control-eligible entry. No candidate or failure has been selected away. This supports an eventual B8-versus-64 transport contrast, not a B1-versus-64 claim.

The public JSON preserves the original closed A/B decision certificate verbatim, including its pre-review `formal_T_frozen_by_root=false` and stopped state. **Root's subsequent T=8 acceptance is a separate review annotation**, not an edit to that historical certificate. The separately created [prospective formal freeze](selected-model-protocol-freeze.json) binds the [four-case plan](../../configs/kafka-selected400-paired-study.json), balanced order and T=8 before any formal load. Archived ladder IDs remain `b1-scalar-w1` and `b8-scalar-w1`; the formal `transport-scalar-w1` label binds to cap 8. The freeze's pre-execution status is an immutable declaration, not a live progress indicator.

No formal paired blocks or effects are reported. The original four formal cases, including the expiry-prone T=8 comparator, are intended only after the separate prospective plan freeze. A/fixed-B/ladder observations are not pooled into formal estimates; missing transport p99 remains missing, and CPU comparisons must keep different useful-work outcomes visible. The earlier [25-tree native reference](NATIVE_REFERENCE.md) remains separate, unchanged evidence. Historical failed/differently controlled reports are preserved. Nothing here establishes a percentage optimisation, model-quality gain, global real-time guarantee or maximum throughput.
