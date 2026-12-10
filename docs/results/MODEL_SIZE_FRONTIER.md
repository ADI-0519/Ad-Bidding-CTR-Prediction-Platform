# Fixed-parent model size, calibration and encoded inference cost

## Predeclared primary comparison

The 100-round sigmoid prefix minus the 400-round sigmoid prefix gave a mean confirmation log-loss difference of **+0.000923453**, with conditional whole-shard 95% interval **[+0.000817845, +0.001030552]**. Positive means the smaller prefix is worse.

**The smaller prefix did not deliver the hoped-for quality–CPU trade-off in this run.** Its held-out log loss was **0.71% higher**, and the paired block-CPU ratios were **1.000** at batch one and **1.015** at batch 64 (100 / 400 rounds). These five-block observations do **not establish a CPU saving**. In particular, the lower ratio of separate marginal cost medians at batch 64 is not the median of matched within-block ratios.

Tuned LR had a nearby log-loss point estimate (**0.130134912** versus **0.130132218** for 400/sigmoid), alongside much lower measured encoded-API CPU. This is **not evidence of equivalent prediction quality** or end-to-end capacity. The raw 400-round prefix had the lowest descriptive log loss (**0.130062054**); it was not substituted for the predeclared reference or selected after confirmation.

This quantifies one fixed trajectory's observed quality gap. There is no predeclared noninferiority margin, so small differences or an interval crossing zero do not establish equivalent quality. These are not independently retuned best-at-budget models.

[Bounded machine-readable results](model-size-frontier-v1.json) include all nine estimators, all partition/shard metrics, primary uncertainty, component summaries and identities—without raw records, IDs or per-call timing arrays.

## Frozen design and provenance

- Reused only old fit labels 15–17, tune 18 and calibration 19. No old test records labelled 20–27 were used by this study.
- The same checksum-verified encoder and parent 400-round boosting trajectory feed actual saved 25/100/200/400-round native slices. **Zero XGBoost training calls** occurred inside this frontier study.
- Five LR C candidates (0.001/0.01/0.1/1/10) were compared on old tune data. Optimization also changed to max_iter 1000 / tol 1e-6; any difference from the old LR is not a C-grid-only causal effect.
- Selected LR C: **0.1**. The same new numeric LR coefficients appear in all eight physical prefix/map bundles; LR is an explicit predictor alias of the full-parent raw bundle.
- Four sigmoid maps were fitted on the same old calibration role. All nine estimator identities were sealed before the exclusive once-only confirmation access claim.
- Confirmation: **300,000 records**, **9,641 positives**, six named shards across three fresh source-partition labels. Source labels are not independently verified original timestamps or arrival order.
- Original class-dependent subsampling makes this released-sample probability quality, not population CTR. Uniform sampling inside two named shards per label is not representative whole-release sampling.
- Development/export consumed **142.891 process-CPU seconds**, including preparation and parity checks, not just optimizer fitting.

## All nine confirmation estimators

LL, Brier and ECE are lower-is-better; AUC and AP are higher-is-better. The primary row is not a test-selected winner.

| Estimator | Log loss | Brier | ROC AUC | AP | ECE, ten bins |
|---|---:|---:|---:|---:|---:|
| 25 / raw | 0.133466420 | 0.030407576 | 0.708128 | 0.085453 | 0.001182 |
| 25 / sigmoid | 0.132995967 | 0.030374709 | 0.708128 | 0.085453 | 0.002048 |
| 100 / raw | 0.131135723 | 0.030184815 | 0.726669 | 0.095568 | 0.000868 |
| 100 / sigmoid **(primary)** | 0.131055671 | 0.030184892 | 0.726669 | 0.095568 | 0.001901 |
| 200 / raw | 0.130430902 | 0.030117066 | 0.732094 | 0.098852 | 0.000444 |
| 200 / sigmoid | 0.130450207 | 0.030122560 | 0.732094 | 0.098852 | 0.001882 |
| 400 / raw | 0.130062054 | 0.030082267 | 0.734468 | 0.100803 | 0.000196 |
| 400 / sigmoid **(reference)** | 0.130132218 | 0.030084753 | 0.734468 | 0.100803 | 0.001898 |
| Tuned LR | 0.130134912 | 0.030108404 | 0.735333 | 0.101293 | 0.001969 |

![All estimators and paired primary-scale uncertainty](model-size-frontier-v1/figures/confirmation-logloss.png)

Sigmoid recalibration lowered log loss at 25 and 100 rounds but raised it at 200 and 400 rounds. At 100 rounds its slightly lower log loss accompanied a slightly higher Brier score; ten-bin ECE increased at all four budgets. These are descriptive outcomes of the frozen maps on these source partitions, not a universal benefit or failure of recalibration.

Lower proper scores alone do not isolate calibration. Uniform ECE is coarse, tail bins can be sparse, and sigmoid/rounding ties need not create new discrimination. Reported outcomes are retained even where calibration or extra trees do not help.

## Every confirmation source partition

| Estimator | 2015-02-28 | 2015-03-01 | 2015-03-02 |
|---|---:|---:|---:|
| 25 / raw | 0.133763528 | 0.131259529 | 0.135376204 |
| 25 / sigmoid | 0.133359432 | 0.130715803 | 0.134912665 |
| 100 / raw | 0.131437666 | 0.128869861 | 0.133099641 |
| 100 / sigmoid | 0.131386259 | 0.128766837 | 0.133013917 |
| 200 / raw | 0.130763303 | 0.128161880 | 0.132367524 |
| 200 / sigmoid | 0.130787604 | 0.128191219 | 0.132371797 |
| 400 / raw | 0.130370308 | 0.127804240 | 0.132011613 |
| 400 / sigmoid | 0.130417186 | 0.127917785 | 0.132061683 |
| Tuned LR | 0.130302669 | 0.128085175 | 0.132016892 |

All per-label Brier/AUC/AP/ECE, prevalence and support appear in the JSON, not only the primary comparison. The paired bootstrap uses 2,000 whole-selected-shard draws, seed 20261206. Six shards/three labels are not independent temporal replications, retraining variance or broad population confidence. Secondary comparisons are exploratory, without multiplicity-free superiority claims.

## Expanded development-only LR search

| C | Tune log loss | Process-CPU seconds | Status |
|---:|---:|---:|---|
| 0.001 | 0.132968207 | 2.000000 | completed |
| 0.01 | 0.130096135 | 3.468750 | completed |
| 0.1 | 0.129685073 | 8.734375 | completed |
| 1 | 0.141634330 | 20.000000 | completed |
| 10 | 0.195295018 | 53.109375 | completed |

## Separately measured encoded-inference component

All nine cases used identical first-64 old calibration feature rows, requested native threads one, CPU **0**, batches one/64, five complete randomized blocks per batch, 20 excluded warm-ups and 2,000 measured calls per case/block: **90 blocks / 180,000 calls / 5,850,000 encoded row occurrences**. Reused rows are not unique samples.

Only the public encoded prediction API is timed: feature transformation, cold loading, HTTP/Kafka, queueing, persistence and deadlines are excluded. Wall quantiles pool calls descriptively; five blocks per batch, not individual calls, are replication units. Whole-block CPU includes timing/loop bookkeeping. Effective CPU accounting can be quantized despite advertised clock resolution; zero call ticks are not zero work. CPU placement is sampled/nonexclusive, not an OS quota or idle-host guarantee. All bundles are loaded, so RSS is whole-process rather than attributable per-model memory.

| Estimator | B1 median wall, us/call | B64 median wall, us/call | B1 median CPU, us/row | B64 median CPU, us/row |
|---|---:|---:|---:|---:|
| 25 / raw | 118.700 | 3106.000 | 140.625 | 45.532 |
| 25 / sigmoid | 124.700 | 3162.150 | 140.625 | 45.288 |
| 100 / raw | 112.800 | 3308.650 | 132.812 | 45.776 |
| 100 / sigmoid | 142.200 | 3377.200 | 140.625 | 49.683 |
| 200 / raw | 112.600 | 3364.500 | 132.812 | 48.462 |
| 200 / sigmoid | 122.300 | 3387.150 | 140.625 | 50.171 |
| 400 / raw | 157.600 | 3592.200 | 171.875 | 52.979 |
| 400 / sigmoid | 134.100 | 3656.500 | 148.438 | 55.298 |
| Tuned LR | 5.800 | 7.900 | 7.812 | 0.122 |

For batch 1, paired 100-sigmoid / 400-sigmoid block-CPU-per-row ratio: median **1.000**, observed block range **[0.917, 1.158]** (5/5 ratios available). Ratios are descriptive, not confidence/equivalence intervals; zero denominators remain null.

For batch 64, paired 100-sigmoid / 400-sigmoid block-CPU-per-row ratio: median **1.015**, observed block range **[0.627, 1.190]** (5/5 ratios available). Ratios are descriptive, not confidence/equivalence intervals; zero denominators remain null.

![Quality versus encoded component CPU](model-size-frontier-v1/figures/quality-compute.png)

These quality/cost observations do not establish an optimal frontier, causal batching speedup, maximum capacity or negligible end-to-end overhead. Separate prior Kafka operating points do not certify these new prefix bundles.

![Reliability with support-scaled markers](model-size-frontier-v1/figures/reliability.png)

All three scientific figures are also provided as adjacent SVG files. HTTP functional evidence and full-source validation are reported separately by the execution controller; this report does not invent unexecuted results.

## Separate HTTP study did not complete

The subsequent HTTP study ended unsuccessfully after six attempted cells, with
two cells unstarted. It is **not a completed controlled HTTP comparison**, and
the encoded-component timings above must not be substituted for HTTP capacity
or deadline evidence. All actors were closed and the original CPU allowance
restored. The ML confirmation and encoded-component phases had already closed
independently; their recorded outcomes are unchanged. Retained per-cell outcomes
and execution limitations are documented in the separate
[prefix HTTP study report](PREFIX_HTTP_STUDY.md).

## Reproduction and study boundaries

The complete study source and protocol were committed and pushed as
[c7d74a0](https://github.com/ADI-0519/Ad-Bidding-CTR-Prediction-Platform/commit/c7d74a0)
before confirmation access. The design is specified in
[native prefixes and shared LR](../specs/064-model-prefixes-and-lr.md),
[sealed development and confirmation](../specs/065-sealed-model-frontier.md) and
[the separate cost contract](../specs/066-prefix-cost-contract.md), with the exact
[frozen protocol](../../configs/model-frontier-protocol.json) and
[confirmation sampling manifest](../../configs/model-frontier-confirmation-sampling.json).

Use the locked Python 3.12 environment and the checksum-bound old prepared data
and selected parent described in [Expanded ML](EXPANDED_ML.md). The retained
local prerequisite paths are `artifacts/ml-expanded-v1/prepared-v2` and
`artifacts/ml-expanded-v1/development/bundle`. These ignored caches are not
included in a source checkout. A newly trained parent is not automatically
interchangeable with the byte-sealed original, even with the same parameters;
the protocol rejects differing prerequisite identities.

Set `OMP_NUM_THREADS`, `MKL_NUM_THREADS` and `OPENBLAS_NUM_THREADS` to `1` before
starting Python. With those prerequisites, use **fresh output generations**:

```shell
uv run --no-sync ctr-platform frontier-fit --protocol configs/model-frontier-protocol.json --prepared artifacts/ml-expanded-v1/prepared-v2 --bundle artifacts/ml-expanded-v1/development/bundle --output artifacts/model-frontier-reproduction-v1/fit
uv run --no-sync ctr-platform frontier-confirm --protocol configs/model-frontier-protocol.json --fitted artifacts/model-frontier-reproduction-v1/fit --output artifacts/model-frontier-reproduction-v1/confirmation
```

Omitting `--data` uses the public CLI's default lazy acquisition: the controller
checks the sealed fit and creates the exclusive access claim before invoking
acquisition or opening confirmation records. An explicit `--data` path may
supply the same canonical role, but does not bypass those checks. A failed
attempt consumes its fitted generation's claim. Rerunning this published
holdout reproduces the same observations: it is **not new independent
confirmation**, nor permission to retune against its outcomes. A new
parent/configuration or outcome-informed selection needs a newly declared
study and previously unused confirmation partitions.

The separate cost measurement uses the existing public
[`benchmark_calibration_bundles`](../../ctr_platform/calibration_efficiency.py)
API, not another scoring or timing implementation. Pass the eight physical
bundle paths and the one LR alias from the sealed fit's `candidates` mapping:

| Case IDs | Bundle paths relative to the new fit output | Predictor |
|---|---|---|
| `prefix025_raw`, `prefix025_sigmoid` | `bundles/prefix025_raw`, `bundles/prefix025_sigmoid` | `xgboost` |
| `prefix100_raw`, `prefix100_sigmoid` | `bundles/prefix100_raw`, `bundles/prefix100_sigmoid` | `xgboost` |
| `prefix200_raw`, `prefix200_sigmoid` | `bundles/prefix200_raw`, `bundles/prefix200_sigmoid` | `xgboost` |
| `prefix400_raw`, `prefix400_sigmoid` | `bundles/prefix400_raw`, `bundles/prefix400_sigmoid` | `xgboost` |
| `logistic_regression` | `bundles/prefix400_raw` (same bundle identity, explicit LR route) | `logistic_regression` |

Use `prefix_parent=artifacts/ml-expanded-v1/development/bundle`, the first 64
canonical old-label-19 calibration **feature dictionaries**, and the frozen
efficiency settings: `batch_sizes=(1, 64)`, `repeats=5`, `calls_per_case=2000`,
`warmup_calls=20`, `seed=20261210`, `cpu_id=0`. The API transforms these rows
once before the measured public encoded calls; confirmation features are not
timing inputs. Establish only a subset allowance of CPU 0 from the calling
process's existing permitted set, verify inheritance, then restore the original
allowance; do not expand the mask or substitute another CPU silently. Requested
native threads remain one via the three environment variables above.

The public result JSON retains all nine bundle IDs and source/protocol/plan
hashes for matching. Numeric costs are observations on the recorded host,
runtime, CPU allowance and concurrent conditions; matching a protocol does not
guarantee identical timing on another host, or even another run of this host.
