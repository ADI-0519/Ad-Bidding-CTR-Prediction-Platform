# Bounded ML follow-up: frozen protocol and completed execution

> **Historical 800k-record study protocol, December 2026.** The once-untouched
> final partitions below are now published observations. The selected 400-tree
> model subsequently received [serving measurements](results/SELECTED_MODEL_ABLATION.md);
> the [results index](results/README.md) distinguishes later model families and
> held-out partitions. Historical remaining-work statements are not current status.

**Executed:** the expanded 800k-row study and one 300k-row future evaluation are
complete. See [results and limitations](results/EXPANDED_ML.md). The user explicitly
advanced offline evaluation before serving certification; this changed sequencing,
not data selection, grid, seed, budget or held-out-test rules. The frozen manifest
retains its historical predeclared status and original checksum deliberately.

The [frozen manifest](../configs/ml-followup-protocol.json) selects **800,000 rows**
from sixteen named shards at the same pinned official Criteo revision. At
protocol freeze only public file metadata was fetched to select paths/checksums;
no outcome summaries informed that selection. Subsequent authorized execution
acquired the exact declared files and sampled rows without changing the protocol.
Selected full-file downloads total **739,182,569 bytes**. Their actual row counts
must support the fixed sample size; insufficient shards cause a visible protocol
failure, not outcome-driven replacement.

Manifest SHA256: `cccaa485fcdc4e18207fd5796b981e3a0896b5ee13b3e19cadcd432093f02914`.
Selection is reconstructible from pinned listing URLs, candidate counts, listing
hashes, explicit source paths/LFS hashes and the deterministic algorithm in the
manifest. Row selection is uniform without replacement **within each selected
shard**, label-independent, fifty thousand rows per shard. It does not establish
representativeness of the full day or release.

| Role | Author-provided day labels | Intended rows |
|---|---|---:|
| Fit | 15–17 February | 300,000 |
| Tune | 18 February | 100,000 |
| Calibrate | 19 February | 100,000 |
| Final test | 20–22 February | 300,000 |

These are release partition labels, not independently verified original calendar
timestamps. Pilot days 15–18 have already been inspected and are development data.
The three final-test days must remain unused for feature, hyperparameter,
calibration or model-complexity selection.

## Fixed comparison and budget

Keep the shared hashed sparse feature transform. Compare three tuned LR C values,
twelve XGBoost development configurations, raw selected XGBoost and separately
sigmoid-calibrated XGBoost. Tune-day log loss selects configurations; calibration
fits only on day 19. The manifest fixes the grid, maximum rounds, early stopping,
seed and initial two CPU-hour development budget. Report timeouts, failed trials
and any budget-driven protocol revision before final test evaluation.

After freezing selections, evaluate final test once: pooled and per-day log loss,
ROC AUC, average precision, Brier score, prevalence and calibration bins with
support. Report paired model loss differences, not a required XGBoost win. Three
days and two shards per day provide limited temporal uncertainty evidence;
millions of replay requests do not create additional independent ML samples.

Criteo documents unequal class subsampling and undisclosed feature semantics.
Calibration here concerns the released sample, not population CTR or real auction
revenue. See the [official source description](https://ailab.criteo.com/download-criteo-1tb-click-logs-dataset/).

## Implemented execution

The shared [sampler](../ctr_platform/sampling.py), development-only
[training](../ctr_platform/training.py), sealed [controller](../ctr_platform/ml_experiment.py)
and [temporal evaluation](../ctr_platform/evaluation.py) implement specs 029 and
032–034. The complete real experiment ran with all 15 trials and final-test access
only after native export, calibration-example HTTP parity and selection completion.
Reproduction commands and exact numerical evidence are in the [report](results/EXPANDED_ML.md).

Test outcomes are now known. Any additional C/rounds/predictor selection using
them makes these development observations and needs a newly predeclared unused
holdout for confirmation. The selected 400-tree bundle still needs its own serving
measurement: old 25-tree throughput must not be transferred to it.
