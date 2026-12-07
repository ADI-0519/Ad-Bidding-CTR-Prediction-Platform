# Spec 003: real baseline training and portable inference

Status: implemented and tested. Depends on [spec 002](002-data-audit.md). Evidence: [development progress](../DEVELOPMENT.md).

## Contract

- **FEATURE-1:** Infer feature names/types from fit records only. Transform categorical values with field-namespaced feature hashing; transform finite numeric values with signed log1p. Missingness is explicit. Unknown categorical values are supported without refitting; unknown fields and type drift fail. Hash dimension and all transformations are versioned. No labels or outcome fields enter inference.
- **FEATURE-2:** LR and XGBoost use the same sparse hashed representation. No full-corpus vocabulary or target encoding; no per-request fitting. Batch and singleton transforms agree.

All-null fit fields have no inferable type and fail with an explicit error; callers can construct an encoder with a declared numeric/categorical schema. Never inspect future partitions to resolve ambiguity. Feature schemas are defensively copied and read-only. Checksums establish corruption detection/content identity, not authenticated provenance; native XGBoost objects must not be mutated by callers.
- **TRAIN-1:** Fit on fit only; select LR regularisation and XGBoost early stopping on tune only; fit a predeclared sigmoid calibrator on calibrate only. Evaluate untouched test once and publish all comparator results. Reject missing/empty/single-class required splits rather than fabricate support.
- **TRAIN-2:** CPU histogram XGBoost with an explicit thread budget, seed, bounded tree count and best-iteration slicing. LR is a serious regularised baseline, not an intentionally poor comparator. A small deterministic synthetic fixture is solely a software test; real-data metrics require provenance.
- **BUNDLE-1:** Store native XGBoost, numeric LR coefficients, feature contract, calibrator and checksum manifest. No pickle/joblib executable deserialization. Bundle ID hashes canonical manifest bytes. Reject corruption, missing files, unsupported versions and invalid metadata before readiness.
- **BUNDLE-2:** One shared `ModelBundle.predict(rows)` implementation produces ordered finite probabilities for training parity, CLI and HTTP. Load once; never refit/mutate on prediction. Default is calibrated XGBoost. Explicit comparators are uncalibrated XGBoost and LR.
- **BUNDLE-3:** Create a new output directory atomically; never silently replace an existing experiment. Save complete training parameters, split manifest, chosen LR C, tree count and metrics alongside the bundle.
- **EVAL-1:** Report log loss, ROC-AUC, average precision, Brier score, observed/predicted prevalence and calibration bins/ECE. Point estimates from this first vertical slice are not confidence intervals, commercial uplift, calibration proof from Brier alone, or a 12% improvement claim.

## Acceptance

Tests exercise real tiny model training, singleton/batch parity, save/load parity, artifact tampering, unknown categories versus fields, numerical missing/zero behavior, invalid feature values, class-support gates and refusal to overwrite. Dataset audit and held-out chronology are separate prerequisites; no transport/throughput guarantee follows.

## Initial experiment settings

Fit LR candidates C={0.1,1,10}; select tune log loss. Fit depth-4 XGBoost for at most 200 trees with tune early stopping (15 rounds), eta=0.1, min_child_weight=5, subsample=colsample_bytree=0.8, regularisation=1, native threads=1, seed=42. Hash dimension=65,536. Fit sigmoid on raw XGBoost margins using the calibration period. These settings are a reproducible starting experiment, not a claim of globally optimal tuning.
