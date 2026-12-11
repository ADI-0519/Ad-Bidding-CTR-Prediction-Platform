**Separately declared control-repair generation.** Exact model identities and the profile are inherited from the public pre-confirmation binding (ancestor plan `56035bc9…ad502`, public freeze commit `6f16f06`). The first generation failed before prediction load; this generation changes the stats-stream/normal-shutdown control implementation only. No model reselection, retraining or prediction-quality reevaluation occurred. The [failed preflight](LINUX_BUDGET_HTTP_PREFLIGHT.md) remains separate.

# Linux HTTP validation of independently selected budgets

## Execution and qualification

Outer execution closed: **True**. Eight-cell paired comparison complete: **True**. Entire pilot/paired/eligible-soak profile passed: **True**. Stop/skip reason: `None`.

Root's no-concurrent-project-work barrier was recorded: **True**. This is an explicit operator/agent pause record, not proof of an idle host, physical CPU separation or absence of ancestor limits.

Models were bound after development and before the confirmation access claim. Prediction-quality selection and the separate encoded component were closed before this serving campaign. No model was selected from HTTP or confirmation outcomes.

The pilot must pass integrity and SLO before higher load. Paired SLO misses remain outcomes; integrity failures stop the schedule. The single ten-minute soak is eligible only if the pilot and all eight paired cells pass. No replacement cell or automatic retry.

**Ten-minute operating point:** 300,000 started and 300,000 completed requests at 500 offered/s; 299,119 useful within the 100 ms full-client budget (**99.7063%**), p99 **8.613 ms**. Dropped/unfinished/unaccounted requests and clock errors: **0 / 0 / 0 / 0**. Retained outcomes include **780 busy (503), 89 transport failures and 101 late responses**; categories overlap and must not be added. This is one conditional soak, not maximum capacity or an independent retraining replicate.

## Every planned cell

| Index | Stage | Model | State | Useful / intended | Dropped | p50 ms | p95 ms | p99 ms | Integrity | SLO |
|---:|---|---|---|---|---:|---:|---:|---:|---|---|
| 0 | pilot | budget400_sigmoid | completed | 100/100 | 0 | 6.259 | 8.282 | 21.222 | True | True |
| 1 | paired | budget100_sigmoid | completed | 29923/30000 | 0 | 4.000 | 5.000 | 8.003 | True | True |
| 2 | paired | budget400_sigmoid | completed | 29922/30000 | 0 | 4.001 | 5.000 | 7.001 | True | True |
| 3 | paired | budget400_sigmoid | completed | 29937/30000 | 0 | 4.000 | 5.000 | 7.999 | True | True |
| 4 | paired | budget100_sigmoid | completed | 29928/30000 | 0 | 4.000 | 5.000 | 8.500 | True | True |
| 5 | paired | budget400_sigmoid | completed | 29916/30000 | 0 | 4.000 | 5.001 | 15.649 | True | True |
| 6 | paired | budget100_sigmoid | completed | 29927/30000 | 0 | 4.001 | 5.001 | 8.510 | True | True |
| 7 | paired | budget100_sigmoid | completed | 29907/30000 | 0 | 4.000 | 5.000 | 8.506 | True | True |
| 8 | paired | budget400_sigmoid | completed | 29919/30000 | 0 | 4.000 | 5.000 | 7.388 | True | True |
| 9 | soak | budget400_sigmoid | completed | 299119/300000 | 0 | 4.000 | 5.001 | 8.613 | True | True |

## Four predeclared paired blocks

Effects are 100 minus 400. These are descriptive paired-block observations, not IID requests, a noninferiority test or a causal OS-only effect.

| Pair | Both locally valid | p99 difference ms | p99 ratio | Useful fraction difference |
|---:|---|---:|---:|---:|
| 1 | True | 1.003 | 1.143 | +0.000033 |
| 2 | True | 0.501 | 1.063 | -0.000300 |
| 3 | True | -7.139 | 0.544 | +0.000367 |
| 4 | True | 1.118 | 1.151 | -0.000400 |

Available paired differences: n=4, median **0.752 ms**, range **[-7.139, 1.118] ms**. No pooled request percentile or confidence interval is inferred.

## Accounting, resources and limits

Each request is one candidate sent to `/predict`. The same first 64 historical
calibration-19 feature rows are replayed throughout; no labels or fresh
confirmation features are transmitted. These repeated requests are serving
observations, not unique ML examples or an additional prediction-quality test.

The fixed 100 ms full-client/request deadline and 99% useful-timely denominator cover all intended starts. HTTP 503/504, transport failures, late replies and dropped work remain failures. Raw k6 percentiles include finished error attempts; absent work has no invented latency. All counters, closure, resource summaries and byte seals are in [the JSON audit](linux-budget-http-v2.json).

The full-client clock starts inside the k6 JavaScript iteration before request
construction and ends after response validation. It excludes pre-iteration
scheduling lag. Full starts and zero drops do not certify fine-grained arrival
jitter or hard-real-time scheduling.

The soak is a separate observed operating point, never pooled into the paired cells. Parent/source affinities are Windows [0,2]/[0]; the Linux container has a one-CPU ceiling, cpuset 2 and 2 GiB memory. Eight inference slots, unchanged numeric predictions and five-second HTTP drain are declared changes from the older Windows attempt, not an identified OS-only or queue-only causal improvement.

Docker Linux cpuset and Windows CPU indices are not proven physically disjoint. Quotas are ceilings, not exclusive physical reservations; Docker Desktop/host ancestors may impose other limits. CLI stats receive times are not kernel sample times.

Resource windows include warm-up and are not precisely aligned measured CPU costs. Source RSS maxima are sampled, not true peaks; Docker memory is not per-model RSS. Inspect retained raw resource series for independent review. No production exchange, maximum capacity, physical reservation or fix of the separate Kafka writer stall is claimed.

The [budget-quality study](BUDGET_SELECTION_STUDY.md) and earlier [failed Windows comparison](PREFIX_HTTP_STUDY.md) have separate source, runtime, model and completion boundaries.

Independent audit errors: `[]`. Missing or failed evidence remains explicitly unknown.
