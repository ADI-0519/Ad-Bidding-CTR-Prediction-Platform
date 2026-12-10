# Spec 055: calibration under source-partition change and serving cost

**Status: calibration extension implemented and evaluated.** This document was
the original research design. [Specs 059–062](059-calibration-maps.md), the
[frozen executable protocol](../../configs/calibration-study-protocol.json) and
[result report](../results/CALIBRATION_STUDY.md) record the realised bounded study.
The quality confirmation completed once. The original CPU-eight cost stage was
rejected before timing; a [separate exploratory CPU-zero component](063-available-cpu-calibration-component.md)
subsequently completed. This is not a completed end-to-end or model-size frontier.
No new records were opened when preparing the earlier draft below; original
protocol/code/data seals remain separate from these post-result status notes.

## Question and contribution

On fixed CPU CTR models, which calibration map/window combinations retain useful
probability quality on held-out source partitions, and what serving cost do they
add? The contribution would be a reproducible, bounded empirical comparison and
quality/latency frontier, not a new calibration algorithm, guaranteed improvement,
12% target, production capacity or causal auction-revenue result.

[Expanded results](../results/EXPANDED_ML.md) already expose labels 15–22 February;
none is a fresh confirmation partition. Keep their report and failed/mixed effects
unchanged. Do not inspect them again to choose a favourable calibration method.
Use the existing selected 400-tree booster, feature encoder and LR coefficients
unchanged; no new base-model search, feature fitting or tree truncation in this
small extension. The historical sigmoid is a retained stale-calibration comparator.

## Data availability and prospective roles

Metadata-only checks on 2026-12-08 verified the pinned official release revision
`e11d69ae913b16cdd7387706a2133def0fdc6ced`: its
[partition listing](https://huggingface.co/api/datasets/criteo/CriteoClickLogs/tree/e11d69ae913b16cdd7387706a2133def0fdc6ced/data?limit=1000)
contains 24 labels, 2015-02-15 through 2015-03-10. The proposed later labels have
250 / 252 / 252 / 254 / 250 file entries for 23 / 24 / 25 / 26 / 27 February,
respectively, with file lengths and LFS SHA256 identifiers available. Repository
acquisition/provenance inspected for this draft covers only the pilot 15–18 and
expanded 15–22 labels. This establishes available candidates, not a completed
unused-data audit or a frozen source selection.

| Proposed role | Source-partition label | New rows |
|---|---|---:|
| Calibration fitting | 2015-02-23 | 100,000 |
| Calibration/window selection | 2015-02-24 | 100,000 |
| Once-only confirmation | 2015-02-25–27 | 300,000 |

Select two shards per label and 50,000 distinct rows per shard with the existing
[manifest sampler](../../ctr_platform/sampling.py). Before acquiring any new shard,
freeze the seed, deterministic label-independent path/row rules, complete pinned
listings and their byte hashes, selected paths/LFS hashes/lengths, exact role counts,
exposure inventory and source-byte total (cap 1,000,000,000 bytes). Unsupported
schema, insufficient rows or overlap fails visibly; no label-driven replacement.
Use a new immutable generation; do not mutate the old protocol or evaluation claim.
Uniform row selection within two named shards per label is not a representative
sample of the whole label or release. Different partition labels alone do not
demonstrate a change in the underlying distribution.

Dates are author-provided partition labels: original calendar timestamps and
within-day ordering are not independently established. Say **source-partition
change**, not verified real-time temporal drift or demonstrated covariate shift.
The [official description](https://ailab.criteo.com/download-criteo-1tb-click-logs-dataset/)
documents unequal positive/negative subsampling and undisclosed feature semantics;
probabilities concern the released sample, not population CTR.

## Matched calibration windows and candidate family

Compare equal **100,000-row** budgets, identical rows across methods within a
window, deterministic ordering, and the same declared CPU/thread budget:

- **Recent:** the 100,000 new calibration rows labelled 23 February.
- **Pooled (limited "global"):** 50,000 rows from the original calibration-only
  19 February role plus 50,000 from the new 23 February role, selected by a frozen
  label-independent identity rule. This is a two-partition eligible pool, not all
  historical traffic. The historical role must be checksum-verified unchanged and
  proved absent from base fitting/selection. Never pool base-fit/tune 15–18 or
  historical final-test 20–22 rows. If that isolation cannot be established, abort
  this window contrast rather than substitute exposed test rows.

Both windows reuse some calibration identities intentionally; their outcomes are
paired comparisons, not independent replications. Sample size is matched, not
class prevalence, independent information or realised fitting cost. Retain the
window's unmodified label distribution; no class rebalancing or prevalence matching.

For each window fit three predeclared maps, plus one shared raw/no-map reference
(seven prospective XGBoost variants). Retain frozen LR and the historical sigmoid
as separately identified comparators; never count them as new fits.

| Map | Definition and required contract |
|---|---|
| Raw | `p = expit(m)` for the frozen booster margin `m`. |
| Sigmoid | `q = expit(s*m+t)`; preserve the existing margin-input fitting convention, and freeze regularisation, convergence limits and nonpositive-slope policy before execution. |
| Isotonic | Fit one nondecreasing map on raw probabilities; freeze endpoint clipping, tie handling and interpolation/export parity. Retain knots and support. |
| Beta | `q = expit(a*log(p)-b*log(1-p)+c)`, with `a,b >= 0`; freeze optimiser, regularisation, convergence limits and numerical handling. Stable log-probabilities can be computed directly from margins. |

The [current sigmoid](../../ctr_platform/model.py) **already contains raw identity**
at `s=1,t=0`; beta contains it at `a=b=1,c=0`. Do not claim beta repairs an identity
omission in this implementation: the
[beta paper](https://proceedings.mlr.press/v54/kull17a.html) discusses logistic
calibration directly on probability scores. Its richer asymmetric map motivates
a comparison, not a promised XGBoost improvement. Isotonic ties can alter ranking;
do not assume AUC invariance. Independent calibration fitting and these limitations
are consistent with [scikit-learn guidance](https://scikit-learn.org/stable/modules/calibration.html).

Freeze exactly six fitting attempts and one bounded cumulative process-CPU budget;
publish fit failures/nonconvergence and abort the planned complete comparison if a
required fit fails. No hidden retries, automatic method dropping, solver sweeps or
using selection/confirmation labels to recover a failed fit. Freeze all solver
settings and the numerical budget in the executable protocol, not after outcomes.

## Selection, sealing and once-only confirmation

Seal all seven candidate artifacts, fitting receipts and source/code identities
before accessing any 24 February selection record. Use that partition only to
select among the seven prospective variants by log loss.
Freeze deterministic tie order, including raw first, and the exact primary contrast
before access. Proposed primary contrast: selected variant minus raw XGBoost on
the confirmation pool; positive means worse. Retain every declared candidate's
result and the method-by-window contrasts as secondary/descriptive comparisons.
No separate selection of a "winning" test day, metric, binning or percentage.

Before opening any 25–27 February record, seal all candidate bundles, deployment
choice, source/data/code hashes, solver/trial outcomes and selection results.
Preserve the [existing one-shot controller principles](034-sealed-ml-experiment.md)
with a distinct generation-scoped claim created before final-file access. This
calibration-only workflow needs its own implementation contract: the current
four-role controller must not be bypassed by mislabelling fitting/selection roles.
Preparation may validate source membership/schema but exposes no confirmation
outcome summaries. No confirmation features determine schema or map parameters.

Report pooled, per-label and per-shard log loss (primary), Brier, ROC AUC, AP,
observed/predicted prevalence, fixed 10-uniform-bin ECE and reliability/support.
Keep one-class/empty-bin limitations and shared float64 log-loss clipping. Proper
scores combine calibration and discrimination; lower Brier or log loss alone is
not proof of better calibration. Fixed support-aware reliability bins are
descriptive, not a search objective.

Use the [existing paired whole-shard procedure](033-temporal-evaluation.md): 2,000
draws, seed 20261206, candidate-minus-reference signs and all six confirmation
shards. Intervals condition on the selected shards and frozen models; three labels
are not enough to establish broad temporal generalisation, shard independence,
retraining variability, equivalence or population confidence. Multiple secondary
contrasts are exploratory; no multiplicity-free superiority claims. A zero or
negative result completes the study without retuning; subsequent changes need
another predeclared unused holdout.

## Quality–serving efficiency comparison

Export checksum-verified numeric map parameters/knots, never executable pickle,
with versioned validation and shared singleton/batch inference. Verify raw-row,
encoded, reload and actual HTTP/Kafka prediction parity on calibration/selection
examples before sealing. No test features serve as preflight inputs.

Measure the exact candidate identities and frozen LR under matched CPU allocations,
native threads, batches, offered rate/deadline, source replay, environment binding,
worker configuration and observation controls. Block-randomize candidate order;
declare repetitions and invalid-run stopping rules before starting. Use development
replay inputs. Hold the transport/workload fixed; an LR native-only microbenchmark
is not comparable to a different model's end-to-end Kafka/HTTP latency.

Publish paired end-to-end p50/p95/p99 and deadline-success/timely-completion rates,
worker CPU-seconds per timely result, RSS and artifact/map size. Keep raw and map
overheads separately where observable. CPU-seconds per timely result is null, not
zero or infinity, when there are no timely results; retain the CPU numerator and
timely-result count.
Report empirical quality/cost nondominance
with uncertainty, not a statistically established optimal frontier or maximum
capacity. If differences are below benchmark noise, retain that result. Existing
25-tree throughput and interrupted 400-tree studies cannot certify these bundles.
Separate component timing from transport-inclusive serving evidence.

[Clipper](https://www.usenix.org/conference/nsdi17/technical-sessions/presentation/crankshaw)
already studies batching, model selection and accuracy/latency tradeoffs;
[Facebook CTR 2014](https://quinonero.net/Publications/predicting-clicks-facebook.pdf)
already motivates data freshness and compute/quality tradeoffs; and
[Ovadia et al. 2019](https://arxiv.org/abs/1906.02530) shows that post-hoc calibration
need not remain reliable under dataset shift. These motivate the bounded study;
none validates this repository's results or establishes novelty of its ingredients.

## Preconditions for freezing

Freeze exact unused-data/provenance inventory and manifest, base-model hashes,
eligible historical calibration IDs, six complete fitting specifications, tie/
failure/numerical policies, CPU budget, bundle format, primary/secondary contrasts,
deployment policy and matched runtime protocol. Add meaningful synthetic isolation,
monotonicity/numerics, native-map parity, sealing and no-test-access checks before
any real fitting. No new performance or quality claim exists until those separate
executions finish with their declared controls.
