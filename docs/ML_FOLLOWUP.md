# Bounded ML follow-up: predeclared, not yet trained

The [frozen manifest](../configs/ml-followup-protocol.json) selects **800,000 rows**
from sixteen named shards at the same pinned official Criteo revision. On
2026-12-06 only public file metadata was fetched to select paths and checksums:
**no new feature rows or final-test labels were downloaded or inspected**.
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

## Execution dependency

First establish trustworthy serving and a stable reference configuration using
the current immutable 25-tree bundle. The [manifest sampler](../ctr_platform/sampling.py)
and [Spec 029](specs/029-manifest-sampling.md) are now implemented and tested on
tiny local Parquet fixtures. They reuse source downloading/checksums/canonical
conversion, select original row indices before Python row conversion and seal
immutable provenance. **The real follow-up corpus has not been acquired**; the
development trial controller and final evaluation remain unimplemented.

After the serving prerequisite, the executable acquisition command is:

```shell
python -m ctr_platform sample --manifest configs/ml-followup-protocol.json --output data/criteo-followup-v1 --max-source-bytes 1000000000
```

Use the configured locked interpreter. This command performs the declared network
download when invoked; it is not part of the default tests. Keep final outcomes
inaccessible to tuning and implement the trial controller separately.
Every changed bundle needs offline/API/Kafka parity and new serving measurements.
Old throughput must not be transferred to a larger model. An optional small
development-selected quality–latency frontier follows, not a broad model sweep.
