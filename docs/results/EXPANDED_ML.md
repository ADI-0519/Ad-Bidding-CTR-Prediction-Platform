# Expanded CTR study: small model differences and mixed calibration effects

## Question and result

How do finite-grid logistic regression, raw XGBoost and separately calibrated
XGBoost compare on later, unused source partitions? This is a reproducible
empirical study, not a novel model or state-of-the-art claim.

The **800,000-row** experiment completed all **15 declared trials** and one final
evaluation on **300,000 future records**, with **9,796 clicks**. XGBoost's pooled
loss point estimates are slightly lower than LR's, but conditional paired
intervals include zero. Neither superiority nor equivalence is established.
Sigmoid calibration helped one future day and worsened log loss on the other two.
No generic prediction-reliability improvement or 12% claim is supported.

Computed evidence: [full report](ml-expanded-v1/report.json),
[execution/provenance](ml-expanded-v1/execution.json),
[frozen input protocol](../../configs/ml-followup-protocol.json).

## Frozen design

Sixteen pinned official Criteo shards, two per author-provided day label, supply
50,000 uniformly selected rows per shard. Sampling is label-independent **within
named shards**, not representative whole-day sampling. Raw source downloads total
739,182,569 bytes. Release partition labels do not independently verify actual
calendar timestamps or within-day chronology.

| Role | Partition labels | Rows |
|---|---|---:|
| Fit | 15–17 February | 300,000 |
| Tune | 18 February | 100,000 |
| Calibrate | 19 February | 100,000 |
| Final test | 20–22 February | 300,000 |

Previously inspected pilot days 15–18 are explicitly development data. Selection
receives only three development roles; final features/labels do not enter tuning.
Preparation mechanically validates/partitions records but publishes no test
outcome summaries. Fit-only schema inference, shared sparse feature hashing and
one shared native prediction implementation are used throughout.

LR selects C from `{0.1,1,10}`. XGBoost searches the declared depth `{2,4,6}` ×
child weight `{5,20}` × learning rate `{0.05,0.1}` grid, with up to 400 rounds and
tune-only early stopping at 20 rounds. All candidates use one native thread and
seed 20261206. Ties retain declared order; no candidate failed or was discarded.
Only after selection does the fixed sigmoid fit calibration-day margins/labels.

Selected LR C was **0.1**, with tune loss 0.129686570. Selected XGBoost used depth
4, child weight 5, learning rate 0.1, subsample/column fractions 0.8, L2=1 and
**400 rounds**. Development used **770.03 process-CPU seconds** against a declared
7,200-second budget. Process-CPU checks are not an OS quota; liblinear is checked
before/after its non-preemptible call. Runtime/thread/affinity metadata is retained;
affinity is not an exclusive reservation.

**Search boundaries matter:** C=0.1 is the strongest regularization tried, and
400 rounds is the boosting cap. This does not bracket globally optimal LR or
boosting complexity. The LR restriction was recorded in a review artifact before
final-test access; neither grid was extended after inspecting test results.

## Final pooled metrics

| Model | Log loss ↓ | ROC AUC ↑ | Average precision ↑ | Brier ↓ | ECE, 10 uniform bins ↓ |
|---|---:|---:|---:|---:|---:|
| Fit-prevalence constant | 0.143866 | 0.500000 | 0.032653 | 0.031588 | 0.001067 |
| Tuned LR | 0.131414 | 0.735327 | 0.107195 | 0.030471 | 0.002195 |
| Raw XGBoost | 0.131058 | 0.737814 | 0.108015 | 0.030435 | 0.000987 |
| Sigmoid XGBoost | 0.131073 | 0.737814 | 0.108015 | 0.030432 | 0.001229 |

Raw XGBoost's relative loss reduction against this tested LR is only **0.271%**
as a point estimate. It is not an accuracy, revenue or reliability improvement.
Calibration's slightly better Brier score does not establish a general benefit:
its pooled log loss and uniform-bin ECE are slightly worse than raw XGBoost's.

The fixed uncertainty procedure draws 2,000 paired resamples of whole source
shards, seed 20261206. Positive differences mean the candidate is worse.

| Paired log-loss difference | Mean | Conditional 95% interval |
|---|---:|---:|
| Raw XGBoost − LR | −0.00035601 | [−0.00072273, +0.00002910] |
| Sigmoid XGBoost − LR | −0.00034169 | [−0.00070872, +0.00005238] |
| Sigmoid − raw XGBoost | +0.00001432 | [−0.00003254, +0.00006214] |

These intervals condition on six selected shards and frozen fitted models. They
do not establish shard independence, whole-release representativeness, population
uncertainty, retraining variance or general future-day reliability. Three dates
and two shards per date are limited temporal evidence, not 300,000 independent
experimental replications. A zero-crossing interval is not an equivalence test.

## Temporal variation

Each future day contributes 100,000 records from two shards.

| Day label | Clicks | LR loss | Raw XGB loss | Sigmoid XGB loss |
|---|---:|---:|---:|---:|
| 20 February | 3,420 | 0.136194 | 0.135719 | 0.135654 |
| 21 February | 3,130 | 0.127916 | 0.127357 | 0.127422 |
| 22 February | 3,246 | 0.130134 | 0.130099 | 0.130143 |

![Daily paired log-loss differences](ml-expanded-v1/figures/day-loss-differences.png)

![Pooled reliability and bin support](ml-expanded-v1/figures/reliability.png)

Reliability markers encode support; high-probability tail bins can contain only
two to seven records and must not be interpreted as stable calibration estimates.
Full bin counts and per-shard metrics remain in the report. Uniform-bin ECE is
descriptive, especially for a low-prevalence target.

## Integrity and reproduction

The selected native bundle was exported and checksum-verified before final data
loading. A completion artifact anchors exact selection bytes, protocol/data/code
hashes and all trial outcomes. An exclusive generation-scoped evaluation claim
is created **before opening test records**; a failed attempt cannot silently
reset it. These are accidental-mutation/re-evaluation guards, not cryptographic
access control over labels already present in local dataset files.

Native raw-row/encoded and round-trip predictors share one implementation.
Eight calibration examples passed actual FastAPI prediction/bid parity at 1e-7
tolerance before selection completion. HTTP serves the predeclared calibrated
predictor; LR/raw are native comparator paths, not separately claimed API modes.
No predictor was switched because of the final ranking.

From the locked Python 3.12 environment, using **new output generations**:

```shell
uv --system-certs sync --locked --group dev --group research
uv run --no-sync ctr-platform sample --manifest configs/ml-followup-protocol.json --output data/followup-reproduction
uv run --no-sync ctr-platform ml-prepare --data data/followup-reproduction/records.jsonl --protocol configs/ml-followup-protocol.json --output artifacts/followup-reproduction/prepared
uv run --no-sync ctr-platform ml-fit --prepared artifacts/followup-reproduction/prepared --output artifacts/followup-reproduction/development
uv run --no-sync ctr-platform ml-evaluate --prepared artifacts/followup-reproduction/prepared --development artifacts/followup-reproduction/development --output artifacts/followup-reproduction/evaluation
```

Set `OMP_NUM_THREADS`, `MKL_NUM_THREADS` and `OPENBLAS_NUM_THREADS` to `1` before
starting Python to match the recorded run. Data/model caches are ignored by Git.
Reproduction uses the same observations; it is not a new untouched test period.
Subsequent hyperparameter/predictor choices informed by these outcomes need a
newly predeclared unused holdout for confirmation.

The original serving-capacity investigation remains separate. This new 400-tree
bundle has **not** been load-certified; old 25-tree throughput cannot be carried
over. Criteo documents unequal class subsampling and undisclosed feature meanings:
results concern the released sample, not population CTR or real auction revenue.
Sources: [official dataset description](https://ailab.criteo.com/download-criteo-1tb-click-logs-dataset/),
[test-isolation guidance](https://scikit-learn.org/stable/common_pitfalls.html#data-leakage),
[calibration guidance](https://scikit-learn.org/stable/modules/calibration.html).

For the existing KCL AI portfolio and Imperial/UCL ML applications, the useful
additional evidence is inspectable experimental judgement: separating selection
from evaluation, quantifying limited uncertainty and reporting an uneven
calibration result. This complements the dissertation/TypiClust work rather than
claiming another novel learning algorithm or guaranteed admissions advantage.
