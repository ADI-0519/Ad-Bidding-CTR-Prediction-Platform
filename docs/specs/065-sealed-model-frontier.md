# Spec 065: sealed fixed-parent model-size study

Status: implemented, validated and executed once on the declared fresh
confirmation. See the [complete results](../results/MODEL_SIZE_FRONTIER.md).

## Fixed development data and family

Use only the checksum-verified old prepared fit (15-17), tune (18) and calibration
(19) source-partition roles. Never open the old test role or records labelled
20-27. The parent encoder and selected 400-round XGBoost weights are fixed.
No new trees, encoder fit, feature search or confirmation-driven selection occurs.

Select one LR baseline across the fixed five C values 0.001/0.01/0.1/1/10 using
tune-role log loss and declared C order for exact ties. Every exported bundle
contains those same selected numeric LR coefficients. Fit four monotone sigmoid
maps on the same calibration role, one for each actual 25/100/200/400-tree prefix.
Keep raw and sigmoid variants of each prefix: eight physical bundles, plus an
explicit LR-predictor alias of the 400-tree raw bundle. A prefix is a serialized
subset of the same fitted ensemble, not an independently retrained tree model.

Exactly five LR trials and four sigmoid fits share the fixed cumulative 1,800
process-CPU-second budget. Preserve failed trial receipts and abort without a
partial-grid winner, solver fallback or hidden retry. Solver settings, source,
runtime, old prepared/selection anchors and numerical policies must match the
frozen protocol before any fitting.

## Shared implementation and sealed assets

Reuse the existing prepared-role loaders, calibration fitter, numeric prefix
exporter and shared model scoring. Bundle proof verifies actual serialized prefix
bytes, method/round identity, parent encoder/tree provenance and identical new
LR-artifact bytes across all eight bundles. Check the exact artifact/trial file
inventory and each manifest's checksums before fit completion and later access.
Metadata must be parsed from the same bounded bytes whose hash was verified.

Use the existing generic stage/claim/input/runtime/failure helpers rather than
another sealing framework. Publish one immutable fit stage with its completed
trial/selection records and candidate identities. No final-feature API warm-up.

## One-shot fresh confirmation

The confirmation API accepts a role path or acquisition callback, never both.
After verifying all fit/code/runtime/protocol/assets, exclusively create the
confirmation-access claim in the fitted generation **before** calling acquisition
or hashing/opening new canonical records. A failed access consumes the claim;
another output path cannot resume or repeat it. New source rows must match the
frozen six-shard manifest for labels 28 February, 1 March and 2 March.

Encode each chunk once. Score one native margin pass per prefix and share it
between that prefix's raw/sigmoid maps; score LR once from the same matrix.
Use the existing pooled/per-partition/per-shard metrics and paired whole-shard
bootstrap. The primary contrast is predeclared **prefix100_sigmoid minus
prefix400_sigmoid log loss**. All other comparisons are secondary/descriptive;
never select a new test winner or infer equivalence from a small difference.

Results concern named released-sample partitions and frozen models, not population
CTR, original calendar chronology, shard independence, retraining variability or
an established optimal serving frontier. Encoded component costs remain distinct
from HTTP/Kafka deadlines and end-to-end throughput.

## Acceptance

Tiny genuine-model fixtures check zero XGBoost training inside the study,
development-only access, five/four fit accounting, exact method/prefix/shared-LR
proof, missing/tampered artifact rejection before callbacks, claim-before-data,
failed-access consumption, source/protocol mutation rejection and four native
margin calls per chunk rather than eight. They are correctness evidence only.

Initial spec-first collection failed because the controller module was absent.
The implemented controller passed 18 tiny actual-model cases, including a real
400-round fixture, with Ruff check/format clean. Independent read-only review
also ran the controller and cost-component tests together: 62 passed. No new
source rows were acquired and no real study was executed by these checks.
