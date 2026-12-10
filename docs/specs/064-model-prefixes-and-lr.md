# Spec 064: frozen boosting prefixes and a development-only LR baseline

Status: implemented and validated; the development-only LR search and frozen
prefix study are now executed. See the [results](../results/MODEL_SIZE_FRONTIER.md).

## One LR implementation, separate declared budgets

`fit_logistic_baseline(fit_matrix, fit_labels, tune_matrix, tune_labels,
cs=(.001,.01,.1,1,10), seed=20261210, cpu_budget_seconds=1800,
*, progress_callback=None)` returns read-only float64 coefficients, scalar
intercept, selected C and all trial receipts. Inputs are nonempty finite CSR
matrices with equal feature dimensions and matching binary integer labels with
both classes. No test/calibration records enter this helper.

The new baseline uses exactly the caller-declared C order, with first-declared
exact ties. Fixed solver settings are liblinear, max_iter 1000, tol 1e-6,
fit_intercept true, intercept_scaling one, dual false, class_weight null,
warm_start false and l1_ratio zero (L2 in the locked runtime). No convergence
warning, failed fit or CPU-budget exhaustion may publish a partial-grid winner.
Expose these as immutable `LR_FIT_SETTINGS`. No hyperparameter or solver retry.

Extract and share the existing LR constructor/fitting/selection loop and trial
receipt machinery with `fit_development`; do not create a second trainer. The
legacy route retains its existing seed, C defaults, liblinear/max_iter=500 and
native default tolerance, preserving valid old outputs and report semantics.
The new baseline's tighter optimization is not a grid-expansion-only causal claim.

## Numeric prefix artifacts

`export_prefix_bundle(base_path, rounds, calibration, coefficients, intercept,
output, report)` publishes a new version-two bundle. Require positive exact-int
round count not exceeding the parent, a validated raw/sigmoid map, finite LR
coefficients of exactly the encoder width and finite scalar intercept. The caller
must provide a lowercase SHA256 `lr_selection_sha256` linking the new LR choice.

The intended experiment uses parent prefixes 25/100/200/400, not independently
optimized/retrained tree budgets. The generic export helper also accepts tiny
prefixes for synthetic correctness tests. Materialize the actual booster slice
`parent[:rounds]` and save it; do not substitute an inference-only iteration range.
Keep encoder bytes exactly equal to the parent; write the same numeric new LR
across all derivatives. Numeric NPZ bytes must be deterministic for identical
coefficients/intercept in the sealed runtime.

Reuse one atomic version-two publication helper with `export_calibrated_bundle`.
The existing calibration-only route still copies all three parent weight files
exactly. Both paths bind initial parent manifest bytes, validate staged artifacts,
recheck all parent artifact seals before publication, never mutate the parent,
overwrite an existing result or publish a partial failed derivative.

Protected derivation metadata includes `derivation=frozen_booster_prefix`,
`parent_bundle_id`, `parent_manifest_sha256`, `parent_tree_sha256`,
`prefix_rounds`, `linear_artifact_sha256` and the caller's LR-selection seal.
Caller metadata cannot override computed parent/prefix identities.

`verify_prefix_derivation(parent_path, candidate_path)` returns those identities
plus `parent_rounds`, `method` and `encoder_sha256`. It validates checksums and
metadata, exact parent encoder bytes, and the candidate's actual stored UBJ bytes
against serialization of `parent[:rounds]`; descriptive metadata alone is not
prefix proof. It does not prove that LR coefficients were scientifically selected;
the study controller must verify the shared LR-selection receipt and all common
coefficient bytes.

## Acceptance

Synthetic tests cover the bounded LR grid, tune-only selection and first-tie
order, convergence/budget failures and trial receipts, invalid encoded/label
inputs, and legacy training compatibility. Genuine tiny boosters test saved
prefix margins against native parent slices, all map reloads through shared
inference, deterministic common LR bytes, prefix/map/linear validation,
checksum-consistent false derivation rejection, source mutation/copy failures,
immutable base bytes and exclusive atomic publication. No real source roles or
capacity measurements belong to these tests.

## Local checks

Acceptance collection failed first because the new APIs did not exist. After
implementation, 17 new tests passed; the combined new/legacy model, calibrated
bundle and training-selection suite passed **53 tests plus 60 subtests**.
The LR budget test uses a controlled process-CPU clock rather than assuming
sub-millisecond CPU accounting on Windows. Legacy coefficients/intercepts match
the original constructor exactly on a genuine tiny fixture. Native saved prefixes,
common new LR bytes and both raw/sigmoid maps pass reload prediction checks.
All owned Python files pass Ruff check/format. No actual study data was opened.
