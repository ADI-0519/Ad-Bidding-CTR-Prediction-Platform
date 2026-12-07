# Criteo vertical-slice pilot

Run date: 2026-12-05. **Real-data integration pilot; no throughput or commercial uplift claim.**

## Data and evaluation

Four pinned official source day shards, first 10,000 rows per selected shard: 40,000 total. Each day has one role; no random cross-day split. Dates are author-provided partition labels, not independently verified original calendar instants. Within-day chronology is unknown.

| Split | Source partition day | Rows | Clicked |
|---|---|---:|---:|
| fit | 2015-02-15 | 10000 | 275 |
| tune | 2015-02-16 | 10000 | 325 |
| calibrate | 2015-02-17 | 10000 | 300 |
| test | 2015-02-18 | 10000 | 323 |

LR regularisation is selected on tune data; XGBoost uses tune early stopping. Sigmoid calibration fits only the separate calibration day. Both models use the same 65,536-dimensional sparse hashed representation; no future vocabulary or target encoding.

## Held-out point estimates

| Predictor | Log loss (lower) | ROC-AUC | Average precision | Brier score (lower) |
|---|---:|---:|---:|---:|
| constant | 0.143057 | 0.500000 | 0.032300 | 0.031280 |
| logistic_regression | 0.132502 | 0.727076 | 0.086005 | 0.030528 |
| xgboost_raw | 0.135509 | 0.687566 | 0.077695 | 0.030701 |
| xgboost | 0.135212 | 0.687566 | 0.077695 | 0.030670 |

**LR outperformed XGBoost on this pilot.** Calibrated XGBoost remains the fixed serving model for the initial tree-serving study; it is not labelled the quality champion. The test results were not used to search for a desired gain. A later scientific comparison needs a predeclared tuning budget and additional held-out data.

Selected LR C: 0.1; retained XGBoost trees: 25; training threads: 1; seed: 42.

## Identity and reproduction

Canonical input SHA256: `9398361a3454c19852515b5c8e605f02bf0c28eeaf026bb5cd0a70ff0a511d6e`.

Bundle ID: `1a01e233a28382a8aa4e49c8c23ba67aa4f1a7c96d9a41a95a414d411f4dbc55`.

The [machine-readable report](criteo-pilot.json) includes source revision, shard hashes, split boundaries, class counts, feature mapping, library versions, effective training parameters, source-file hashes, and calibration bins. Large raw files and bundles remain local under ignored directories; reproduce them using the [quickstart](../../README.md).

This run was repeated after code-hardening and provenance changes with identical model settings and identical test log losses. That repeat is a consistency check, not an independent experiment or a fresh unseen test.

## Serving verification

A real Uvicorn process loaded this bundle. Loopback HTTP health, two-row prediction parity against offline inference, simulated bid arithmetic, bundle identity and OpenAPI endpoints passed. The process was stopped after the check. A 5,000 ms local budget was used for correctness verification, not an auction-latency claim.

## Limitations

- Convenience sampling from one shard per day is not representative daily sampling or a full-dataset benchmark.
- Original class-dependent subsampling limits probability interpretation to the released sample domain.
- No confidence intervals or repeated independent held-out days; these are point estimates, not a robust quality-improvement claim.
- Anonymous CTR features cannot establish real auction economics. USD click values/floors are simulation inputs.
- Brier/log loss alone do not prove calibration; use the saved reliability bins and future expanded evaluation.
- No Kafka worker, broker-failure experiment or sustained-load result exists in this slice.
- Data licence is CC-BY-NC-SA-4.0; source attribution and provenance are retained separately from code.
