# Calibration quality and encoded serving cost

## Main result

The **preselected pooled-beta map** reduced confirmation log loss from
**0.137124023 to 0.137077912** on 300,000 once-only confirmation records:
**-0.000046111**, or **0.0336% relative reduction**. Its paired whole-shard
95% interval was **[-0.000086071, -0.000014591]**, conditional on the six named
shards and frozen models. The interval excludes zero for this bounded primary
comparison; it is not population confidence or broad temporal generalisation.

This is a modest, mixed-metric finding: selected-map Brier score increased from
**0.03203212 to 0.03203240**. The results do not establish universal probability
calibration improvement, recency superiority or zero serving cost.

[Machine-readable bounded results](calibration-study-v1.json) retain all candidates,
cohorts, component summaries and source/stage hashes. No raw rows, event IDs,
per-call timing arrays or isotonic knot arrays are published there.

## Frozen design and access boundaries

- Base weights, 65,536-feature encoder and LR coefficients remained unchanged
  from the selected 400-tree parent; this is not a new base-model search.
- **500,000 new records**, two predeclared shards per source-partition label:
  100,000 labelled 23 February for calibration, 100,000 labelled 24 February for
  selection, and 300,000 labelled 25-27 February for confirmation.
- Recent calibration used all 100,000 new fitting rows. Pooled calibration used
  50,000 checksum-verified historical calibration-only rows labelled 19 February
  plus 50,000 new fitting rows, chosen by frozen identity hashes. Budgets match
  row counts, not prevalence or independent information; overlapping calibration
  identities make these paired comparisons, not independent replications.
- Sigmoid, isotonic and beta were fitted once per window: **six fits**, plus raw.
  All seven candidate bundles were sealed before selection. Historical sigmoid
  and frozen LR are two descriptive comparators, not extra selected candidates.
- Selection used log loss and exact raw-first tie order. **Pooled beta was chosen
  before confirmation access.** The exclusive confirmation claim preceded its
  acquisition callback and record hashing; it remains consumed.
- Each encoded chunk produced native margins once, shared by all maps. Numeric
  bundle reload, singleton/batch, API and worker-path parity were tested before
  real execution. No confirmation feature fitted the schema or warmed deployment.

These are author-provided source labels, not independently verified original
calendar timestamps or arrival order. The released data uses unequal class
subsampling, so this concerns released-sample probability quality, not population
CTR. Uniform rows within two named shards are not representative release-wide
sampling. Absolute losses should not be compared as before/after gains against
[the older evaluation](EXPANDED_ML.md), which used different final partitions.

The complete fit/export stage consumed **19.75 process-CPU seconds** under the
fixed one-native-thread environment, including record parsing, transformation,
base scoring, bundle export and parity checks, not six optimizer fits alone.
Fixed solver settings and individual fit receipts remain in the sealed archive.

## All confirmation candidates

Only the marked row is the preselected primary candidate. Lower values are better
for loss, Brier and ECE; higher AUC is better. AP, predicted/observed prevalence
and all nine models' partition-cohort metrics are retained in the JSON.

| Candidate | Selection loss | Confirmation loss | Brier | ROC AUC | ECE, 10 uniform bins |
|---|---:|---:|---:|---:|---:|
| raw | 0.132985087 | 0.137124023 | 0.03203212 | 0.731252 | 0.002150 |
| recent_sigmoid | 0.132960516 | 0.137059995 | 0.03202806 | 0.731252 | 0.000873 |
| recent_isotonic | 0.133363299 | 0.137559369 | 0.03204259 | 0.730542 | 0.000818 |
| recent_beta | 0.132951493 | 0.137054198 | 0.03202811 | 0.731252 | 0.000885 |
| pooled_sigmoid | 0.132949192 | 0.137077228 | 0.03202942 | 0.731252 | 0.001467 |
| pooled_isotonic | 0.135526056 | 0.138888632 | 0.03203733 | 0.730892 | 0.001270 |
| pooled_beta **(selected)** | 0.132940498 | 0.137077912 | 0.03203240 | 0.731252 | 0.001380 |
| historical_sigmoid | 0.132986722 | 0.137059455 | 0.03202684 | 0.731252 | 0.000628 |
| logistic_regression | 0.133372852 | 0.137714097 | 0.03209981 | 0.728176 | 0.003685 |

Several descriptive rows, including **recent beta** and the **historical sigmoid**,
have lower confirmation loss than the preselected pooled beta. We do **not**
replace the deployment decision with the test winner. A fresh calibration window
was not universally better than historical calibration. Isotonic's lower coarse
ECE accompanied worse log loss/Brier and lower ranking metrics; lower ECE alone
is not an adequate success criterion. Strictly monotone parametric maps preserved
AUC/AP; isotonic ties can alter ranking. Coarse bins and sparse tails limit the
calibration interpretation, and lower proper scores alone do not isolate it.

| Source-partition label | Records | Raw loss | Preselected pooled-beta loss | Paired difference |
|---|---:|---:|---:|---:|
| 2015-02-25 | 100,000 | 0.133068392 | 0.133060471 | -0.000007921 |
| 2015-02-26 | 100,000 | 0.140540202 | 0.140462167 | -0.000078035 |
| 2015-02-27 | 100,000 | 0.137763475 | 0.137711098 | -0.000052377 |

Differences were negative in each of the six selected shards, but their magnitudes
varied. Bootstrap replication units are **whole observed shards**, with 2,000
paired draws and seed 20261206. There are only three partition labels and two
shards per label. Independence, representativeness, retraining variance and broad
future-distribution reliability are not established. Secondary contrasts are
exploratory, without multiplicity-free superiority or equivalence claims.

## Separately declared encoded-inference component

The original whole orchestration remains **failed**: after all quality stages
completed, its requested **CPU 8** cost component was rejected during setup as
outside the inherited allowance. It produced **no completed timing blocks**.
Nothing relabels that failure or reevaluates confirmation.

[Spec 063](../specs/063-available-cpu-calibration-component.md) then declared a
separate **exploratory CPU 0** component, chosen by availability rather than
observed speed. It used unchanged validated code, identical first 64 calibration
feature rows, native threads one, batches 1/64, five complete randomised blocks
per batch, 20 warm-up and 2,000 measured calls per case/block: **90 blocks,
180,000 calls and 5.85 million encoded row occurrences**. Reuse is not unique
observations. Cases were block-balanced, not exactly position/pairwise balanced.

The public `predict_encoded` path was timed after feature transformation and
loading. It excludes hashing/CSR construction, cold loading, HTTP/Kafka, queueing,
persistence and deadlines. Wall quantiles pool calls descriptively; **blocks, not
calls, are replication units**. CPU is whole-block process time amortised by rows;
its effective accounting granularity is coarser than advertised clock resolution.
A zero CPU tick is not zero work. RSS includes all loaded bundles, not per-model
memory. Bundle sizes include tree/LR/report files; they are not standalone model
sizes or a model-size frontier.

| Candidate | B1 median wall, us/call | B64 median wall, us/call | B1 median block CPU, us/row | B64 median block CPU, us/row |
|---|---:|---:|---:|---:|
| raw | 114.10 | 3399.50 | 132.812 | 51.392 |
| recent_sigmoid | 114.00 | 3427.90 | 125.000 | 51.880 |
| recent_isotonic | 117.10 | 3453.65 | 132.812 | 52.124 |
| recent_beta | 115.20 | 3528.65 | 132.812 | 51.514 |
| pooled_sigmoid | 109.50 | 3423.35 | 125.000 | 51.392 |
| pooled_isotonic | 115.80 | 3444.05 | 140.625 | 50.781 |
| pooled_beta | 113.50 | 3418.45 | 125.000 | 51.636 |
| historical_sigmoid | 105.50 | 3442.30 | 117.188 | 51.758 |
| logistic_regression | 5.50 | 7.60 | 7.812 | 0.122 |

Those are marginal case summaries, **not paired treatment effects**. Across five
matched-repeat pairs, pooled-beta/raw CPU-per-row ratios had median
**1.0588** at B1 (range **0.7727-1.1538**) and
**1.0024** at B64 (range **0.9792-1.3930**).
No cost-equivalence interval/margin or end-to-end cost neutrality is established.
Ratios of marginal medians can reverse a paired comparison's sign and are not
substituted for these paired summaries.

The component completed with source, encoded inputs and bundles unchanged,
affinity restored and no cleanup errors. CPU placement was nonexclusive;
validated code checks and restoration receipts are not a per-block observed-mask
timeline, verified OS quota or proof of an idle host. These component times do not
certify the recalibrated bundles at the earlier Kafka operating point.

## Figures and source trail

- [Confirmation log loss](calibration-study-v1/figures/confirmation-logloss.svg)
- [Reliability/support](calibration-study-v1/figures/reliability.svg)
- [Exploratory quality-compute comparison](calibration-study-v1/figures/quality-compute.svg)

The JSON includes exact protocol, source-tree, parent, map/bundle and stage seals,
plus both the original failure and separate component-plan/report hashes. Numeric
map metadata is limited to coefficients and knot counts (104 recent / 108 pooled
isotonic knots). Every candidate retains identical base encoder/tree/LR bytes.
Correctness validation passed **758 tests, including eight real-Kafka tests**, at
**90.93% combined line/branch coverage**; this is not performance evidence.

## Reproduction, not a new untouched confirmation

Use the pinned environment and byte-verified parent/prepared calibration role
from [the expanded study](EXPANDED_ML.md). The supplied protocol binds their exact
hashes. A regenerated parent with different bytes requires a separately frozen
protocol **before** data access; do not silently rewrite the published anchors.
The published confirmation labels are now exposed: reproducing this result is
not a new independent confirmation. Replace every placeholder with an exclusive
new generation; the real study's claims/outputs are consumed and must not resume.

```powershell
$env:OMP_NUM_THREADS = "1"
$env:MKL_NUM_THREADS = "1"
$env:OPENBLAS_NUM_THREADS = "1"
uv run --no-sync ctr-platform sample --manifest configs/calibration-fit-sampling.json --output "data/<fresh-generation>/calibration"
uv run --no-sync ctr-platform calibration-fit --protocol configs/calibration-study-protocol.json --data "data/<fresh-generation>/calibration/records.jsonl" --historical "<verified-parent-calibrate.jsonl>" --bundle "<verified-parent-bundle>" --output "artifacts/<fresh-generation>/fit"
uv run --no-sync ctr-platform calibration-select --protocol configs/calibration-study-protocol.json --fitted "artifacts/<fresh-generation>/fit" --output "artifacts/<fresh-generation>/selection"
uv run --no-sync ctr-platform calibration-confirm --protocol configs/calibration-study-protocol.json --fitted "artifacts/<fresh-generation>/fit" --selection "artifacts/<fresh-generation>/selection" --output "artifacts/<fresh-generation>/confirmation"
```

Do not pre-sample selection/confirmation: omitting `--data` makes each controller
create its access claim before its acquisition callback. A failed claim remains
consumed. The component is a separate explicitly declared experiment, not an
automatic CPU substitution or consequence of running these quality commands.
