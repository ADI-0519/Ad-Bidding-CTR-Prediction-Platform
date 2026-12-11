**Failed preflight, not a serving measurement.** The pilot reached health/runtime validation but the stats observer failed before the k6 prediction source was started. All nine higher-load slots remained unstarted. No prediction latency, throughput or model-size effect was measured. The original exit-143 classification is retained; later diagnosis of normal SIGTERM completion does not make this preflight valid.

# Linux HTTP validation of independently selected budgets

## Execution and qualification

Outer execution closed: **True**. Eight-cell paired comparison complete: **False**. Entire pilot/paired/eligible-soak profile passed: **False**. Stop/skip reason: `first cell integrity/resource/source/closure failure`.

Root's no-concurrent-project-work barrier was recorded: **True**. This is an explicit operator/agent pause record, not proof of an idle host, physical CPU separation or absence of ancestor limits.

Models were bound after development and before the confirmation access claim. Prediction-quality selection and the separate encoded component were closed before this serving campaign. No model was selected from HTTP or confirmation outcomes.

The pilot must pass integrity and SLO before higher load. Paired SLO misses remain outcomes; integrity failures stop the schedule. The single ten-minute soak is eligible only if the pilot and all eight paired cells pass. No replacement cell or automatic retry.

## Every planned cell

| Index | Stage | Model | State | Useful / intended | Dropped | p50 ms | p95 ms | p99 ms | Integrity | SLO |
|---:|---|---|---|---|---:|---:|---:|---:|---|---|
| 0 | pilot | budget400_sigmoid | failed | unknown | unknown | unknown | unknown | unknown | False | None |
| 1 | paired | budget100_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |
| 2 | paired | budget400_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |
| 3 | paired | budget400_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |
| 4 | paired | budget100_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |
| 5 | paired | budget400_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |
| 6 | paired | budget100_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |
| 7 | paired | budget100_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |
| 8 | paired | budget400_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |
| 9 | soak | budget400_sigmoid | unstarted / conditional not released | unknown | unknown | unknown | unknown | unknown | None | None |

## Four predeclared paired blocks

Effects are 100 minus 400. These are descriptive paired-block observations, not IID requests, a noninferiority test or a causal OS-only effect.

| Pair | Both locally valid | p99 difference ms | p99 ratio | Useful fraction difference |
|---:|---|---:|---:|---:|
| 1 | False | unknown | unknown | unknown |
| 2 | False | unknown | unknown | unknown |
| 3 | False | unknown | unknown | unknown |
| 4 | False | unknown | unknown | unknown |

## Accounting, resources and limits

The fixed 100 ms full-client/request deadline and 99% useful-timely denominator cover all intended starts. HTTP 503/504, transport failures, late replies and dropped work remain failures. Raw k6 percentiles include finished error attempts; absent work has no invented latency. All counters, closure, resource summaries and byte seals are in [the JSON audit](linux-budget-http-v1.json).

The soak is a separate observed operating point, never pooled into the paired cells. Parent/source affinities are Windows [0,2]/[0]; the Linux container has a one-CPU ceiling, cpuset 2 and 2 GiB memory. Eight inference slots, unchanged numeric predictions and five-second HTTP drain are declared changes from the older Windows attempt, not an identified OS-only or queue-only causal improvement.

Docker Linux cpuset and Windows CPU indices are not proven physically disjoint. Quotas are ceilings, not exclusive physical reservations; Docker Desktop/host ancestors may impose other limits. CLI stats receive times are not kernel sample times.

Resource windows include warm-up and are not precisely aligned measured CPU costs. Source RSS maxima are sampled, not true peaks; Docker memory is not per-model RSS. Inspect retained raw resource series for independent review. No production exchange, maximum capacity, physical reservation or fix of the separate Kafka writer stall is claimed.

The [budget-quality study](BUDGET_SELECTION_STUDY.md) and earlier [failed Windows comparison](PREFIX_HTTP_STUDY.md) have separate source, runtime, model and completion boundaries.

Independent audit errors: `[]`. Missing or failed evidence remains explicitly unknown.
