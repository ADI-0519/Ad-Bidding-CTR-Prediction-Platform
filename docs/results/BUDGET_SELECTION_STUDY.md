# Budget-specific model selection and inference cost

## Predeclared primary comparison

100-round sigmoid minus 400-round sigmoid confirmation log loss: **+0.000775976**, conditional selected-whole-shard 95% interval **[+0.000665641, +0.000903193]**. Positive means the smaller estimator is worse.

No noninferiority margin was declared. Small differences or an interval crossing zero do not establish equivalent quality. This is budget-specific selection within a declared grid, not a globally optimal frontier.

[Machine-readable results](budget-selection-v1.json) retain all nine estimators, all cohort metrics, twelve training receipts, 48 validation scores and the identity/uncertainty/cost context.

## Fixed design and actual training

Used only old fit 15-17, tune 18 and calibration 19 roles. Twelve fresh fixed-parameter 400-round training trajectories covered depth 2/4/6 crossed with eta .05/.1/.2/.3, child weight five, fixed original tree seed 20261206, binary-logistic/hist and one native thread. No checkpoint continuation, learning-rate schedule or early stopping was used.

Every trajectory supplied actual saved 25/100/200/400-round prefixes to tune-only selection. Each budget selected separately from the same twelve configurations, keeping declared order on exact ties. Thus there were **12 training calls and 48 validation candidates**, not 48 independent training replicates. Genuine tiny-model tests checked prefix equivalence against standalone low-round fits in the pinned runtime.

One sigmoid per selected budget used only old calibration-19 rows. The same prior development-selected LR coefficients and encoder were reused: **zero new LR fits**. Raw and sigmoid variants remain fixed, not selected using final outcomes.

Development/preparation/export/parity verification consumed **300.781 process-CPU seconds**, within a 1800-second cumulative limit; this is not optimizer-only time.

One-shot confirmation covered **300,000 records** (10,295 positives) from six selected shards across three new release partition labels. These labels are not independently verified original timestamps. Released class-dependent subsampling limits probability-quality conclusions to the sampled release domain.

## All selected configurations and actual complexity

Rounds alone are not equal storage or compute: selection can change depth and tree shape.

| Budget | Selected trial | Depth | Eta | Tune LL | Trees | Nodes | Leaves | Native bytes |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 25 | xgboost-0011 | 6 | 0.3 | 0.131701581 | 25 | 1477 | 751 | 67578 |
| 100 | xgboost-0009 | 6 | 0.1 | 0.130446805 | 100 | 5740 | 2920 | 262106 |
| 200 | xgboost-0009 | 6 | 0.1 | 0.130042038 | 200 | 9018 | 4609 | 439805 |
| 400 | xgboost-0005 | 4 | 0.1 | 0.129687704 | 400 | 7652 | 4026 | 525930 |

The selected 200-round model contains **9,018 nodes**, versus **7,652** for 400 rounds. Fewer boosting rounds did not imply fewer stored nodes; the depth and byte measurements matter.

## All 48 tune scores

| Trial | Depth | Eta | LL25 | LL100 | LL200 | LL400 | CPU s |
|---|---:|---:|---:|---:|---:|---:|---:|
| xgboost-0000 | 2 | 0.05 | 0.137775904 | 0.134154417 | 0.132713054 | 0.131375697 | 14.297 |
| xgboost-0001 | 2 | 0.1 | 0.135709153 | 0.132557988 | 0.131268337 | 0.130333014 | 13.562 |
| xgboost-0002 | 2 | 0.2 | 0.134226740 | 0.131497652 | 0.130560885 | 0.130000730 | 10.172 |
| xgboost-0003 | 2 | 0.3 | 0.133588182 | 0.131114400 | 0.130474730 | 0.130253961 | 11.250 |
| xgboost-0004 | 4 | 0.05 | 0.135639578 | 0.132231185 | 0.130940763 | 0.130059251 | 20.891 |
| xgboost-0005 | 4 | 0.1 | 0.133824765 | 0.131002345 | 0.130129486 | 0.129687704 | 19.906 |
| xgboost-0006 | 4 | 0.2 | 0.132401055 | 0.130473341 | 0.130158693 | 0.130111222 | 16.875 |
| xgboost-0007 | 4 | 0.3 | 0.132014298 | 0.130635282 | 0.130603789 | 0.131385476 | 18.625 |
| xgboost-0008 | 6 | 0.05 | 0.134671021 | 0.131318681 | 0.130311404 | 0.129764425 | 33.953 |
| xgboost-0009 | 6 | 0.1 | 0.132828701 | 0.130446805 | 0.130042038 | 0.129999981 | 27.391 |
| xgboost-0010 | 6 | 0.2 | 0.131866773 | 0.130686700 | 0.130669087 | 0.131598441 | 29.250 |
| xgboost-0011 | 6 | 0.3 | 0.131701581 | 0.131366530 | 0.131789874 | 0.134266917 | 25.719 |

## All confirmation estimators

LL/Brier/ECE are lower-is-better; AUC/AP higher-is-better. Secondary comparisons are exploratory, not multiplicity-free superiority tests.

| Estimator | Log loss | Brier | ROC AUC | AP | ECE, ten bins |
|---|---:|---:|---:|---:|---:|
| 25 / raw | 0.139284507 | 0.032297782 | 0.713831 | 0.091844 | 0.002643 |
| 25 / sigmoid | 0.139235066 | 0.032288107 | 0.713831 | 0.091844 | 0.000734 |
| 100 / raw | 0.138078613 | 0.032139647 | 0.723201 | 0.099195 | 0.001528 |
| 100 / sigmoid | 0.138033185 | 0.032138956 | 0.723201 | 0.099195 | 0.000352 |
| 200 / raw | 0.137651066 | 0.032096403 | 0.726883 | 0.101623 | 0.001961 |
| 200 / sigmoid | 0.137618123 | 0.032091935 | 0.726883 | 0.101623 | 0.000326 |
| 400 / raw | 0.137279567 | 0.032034921 | 0.729141 | 0.105103 | 0.001553 |
| 400 / sigmoid | 0.137257209 | 0.032031865 | 0.729141 | 0.105103 | 0.000452 |
| Frozen tuned LR | 0.137232084 | 0.032034726 | 0.730291 | 0.105591 | 0.002724 |

The 100-round sigmoid model has **0.565% higher log loss** than the 400-round reference on this same confirmation set. This is an observed quality difference, not a noninferiority result.

The earlier single-parent study used different confirmation partitions. Its loss values and component measurements are not a before/after baseline for this study; do not attribute cross-study differences to tuning or pool their outcomes.

The frozen LR minus 400-sigmoid log-loss point difference is **-0.000025125**, with exploratory conditional interval **[-0.000225539, +0.000190896]**. A nearby point estimate is not equivalence, and this secondary contrast does not establish general model superiority.

![All estimators and paired differences](budget-selection-v1/figures/confirmation-logloss.png)

## Every source-partition log loss

| Estimator | 2015-03-03 | 2015-03-04 | 2015-03-05 |
|---|---:|---:|---:|
| 25 / raw | 0.137768283 | 0.134979121 | 0.145106116 |
| 25 / sigmoid | 0.137742155 | 0.135005906 | 0.144957135 |
| 100 / raw | 0.136605941 | 0.133767640 | 0.143862258 |
| 100 / sigmoid | 0.136559687 | 0.133785176 | 0.143754692 |
| 200 / raw | 0.136107334 | 0.133340422 | 0.143505442 |
| 200 / sigmoid | 0.136092757 | 0.133378914 | 0.143382697 |
| 400 / raw | 0.135700323 | 0.132924200 | 0.143214179 |
| 400 / sigmoid | 0.135697607 | 0.132972410 | 0.143101609 |
| Frozen tuned LR | 0.135591201 | 0.132840965 | 0.143264086 |

Sigmoid calibration has worse partition-level log loss at all four budgets on **2015-03-04**. Pooled calibration outcomes therefore do not establish a uniform benefit across source partitions.


All per-label/per-shard metrics and supports are in the JSON. The 2,000-draw paired whole-shard bootstrap conditions on six selected shards and frozen predictions; three labels and six shards do not establish temporal replication, population confidence or training/development-selection uncertainty. Lower proper scores do not isolate calibration; uniform ECE is coarse and tails can be sparse.

## Encoded inference component

All nine fixed estimator identities used first 64 old calibration-19 feature rows, native threads one, CPU0, batches one/64 and five complete randomized blocks, excluding 20 warm-ups before 2,000 measured calls per case/block. All 90 blocks / 180,000 calls / 5,850,000 repeated encoded row occurrences completed. These are not unique quality samples.

| Estimator | B1 wall p50, us/call | B64 wall p50, us/call | B1 CPU median, us/row | B64 CPU median, us/row |
|---|---:|---:|---:|---:|
| 25 / raw | 99.800 | 2543.300 | 125.000 | 38.696 |
| 25 / sigmoid | 102.700 | 2550.300 | 109.375 | 40.039 |
| 100 / raw | 103.800 | 2711.050 | 117.188 | 41.992 |
| 100 / sigmoid | 101.300 | 2712.950 | 117.188 | 41.260 |
| 200 / raw | 113.300 | 2848.150 | 125.000 | 43.945 |
| 200 / sigmoid | 112.500 | 2839.850 | 117.188 | 43.579 |
| 400 / raw | 128.000 | 2999.500 | 148.438 | 43.457 |
| 400 / sigmoid | 119.650 | 3038.450 | 148.438 | 46.387 |
| Frozen tuned LR | 5.700 | 7.800 | 7.812 | 0.244 |

Batch 1 paired 100/400 sigmoid CPU-per-row ratios: median **0.789**, observed range **[0.737, 1.000]** (5/5 finite denominators). These are descriptive blocks, not confidence/equivalence intervals or a causal speedup.

Batch 64 paired 100/400 sigmoid CPU-per-row ratios: median **0.893**, observed range **[0.666, 0.945]** (5/5 finite denominators). These are descriptive blocks, not confidence/equivalence intervals or a causal speedup.

Whole-block CPU includes loop/clock bookkeeping and may be quantized. Zero call ticks do not mean zero work. All models are loaded, so RSS is whole-process, not per-model memory. The component excludes transforms, cold loading, HTTP/Kafka, queues, persistence and deadlines; separate serving results cannot be substituted.

![Prediction quality and component CPU](budget-selection-v1/figures/quality-compute.png)

![Support-aware reliability](budget-selection-v1/figures/reliability.png)

## Reproduction and boundaries

Follow the [fixed protocol](../../configs/budget-study-protocol.json), [sampling manifest](../../configs/budget-confirmation-sampling.json) and [spec 069](../specs/069-budget-specific-model-selection.md). Restore exact ignored parent/linear/old prepared prerequisites; a newly retrained parent or altered encoder is not interchangeable. Use the public `fit_budget_study` and `confirm_budget_study` APIs with fresh output directories and the declared stage order. Confirmation's lazy acquisition callback runs only after its exclusive claim.

Reevaluating these published final rows is reproduction, not an independent untouched confirmation and not a basis for retuning this result. A changed design needs new prospective controls/data. Timing is hardware/environment-specific and not guaranteed portable. This report's source is closed aggregate metadata only; it did not reopen records, fit, rescore, or run a benchmark.

Separate serving work is recorded in the [Linux HTTP report](LINUX_BUDGET_HTTP.md). Its first generation failed preflight before any k6 POST despite a healthy Epoll server; that is not capacity evidence. Any later generation is separately declared. The completed quality/component stages do not substitute for a completed HTTP or Kafka comparison.

SVG versions are adjacent to all three PNG figures.
