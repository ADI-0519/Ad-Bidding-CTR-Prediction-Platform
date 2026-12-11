# Spec 071: cost measurement of independently selected tree budgets

Status: implemented and focused-tested; no real study execution.

## Explicit lineage, not arbitrary different trees

Extend the existing encoded-cost API with optional
`budget_fit: tuple[Path, Path] | None`, containing the independent-budget study's
protocol path and fitted generation. It is mutually exclusive with
`prefix_parent`. Neither the default identical-weight contract nor the existing
verified-frozen-prefix contract changes.

The new mode is named `independent_budget_selection`. It is not a switch that
accepts arbitrary model differences. Before any timed or warm-up call, invoke
`budget_study._verify_fit` on the exact protocol/generation to verify its complete
training/selection/native-model receipts. The nine cost case names, resolved
paths, predictors and bundle identities must exactly match that sealed fit:

- raw and sigmoid `budget025`, `budget100`, `budget200`, `budget400`;
- one `logistic_regression` alias of `budget400_raw`.

Tree cases use the stored map through `xgboost`, never the `xgboost_raw` bypass.
All cases must still share exact encoder and LR coefficient bytes. Native tree
differences are permitted only through the verified independent-selection study.

## Seal boundaries and publication

Capture the protocol, fit-report and fit-completion byte hashes before invoking
the verifier. Require the returned protocol/fit identities and read-back hashes
to equal those original hashes. Bind every file in the fit's verified inventory,
including native trajectories and selection receipts, not just deployed bundles.
This prevents setup-time re-adoption of changed study metadata.

Record these identities and input-file seals in the component plan/report.
Recheck them after measured blocks, after restoring own affinity and before
publishing the final report. Also re-run the controller's full inventory/selection
verifier before publication, with hashes checked before/after, to reject extra
trial/model entries as well as changes to existing files. A file change or lost proof is a failed generation;
preserve its blocks and error, restore own affinity, and publish no success.
Protect the fitted generation and protocol from overlapping output paths.

Use the existing inference API, encoded inputs, clocks, schedule, timing records,
affinity control, aggregation and failure machinery. No second benchmark engine,
relaxed model-loader path, dataset acquisition, fitting or new throughput claim.

## Acceptance

Synthetic tests use genuine independent tiny boosters/maps behind a controlled
verifier fixture. They establish API delegation and sealed family enforcement,
not scientific selection or performance. Cover exactly nine routes, incompatible
shared bytes, path/identity/predictor mismatch, missing proof, exclusive modes,
metadata changes during verification, selection changes during timing and
publication, protected paths and affinity restoration. Existing default and
frozen-prefix regressions must remain unchanged and passing. The independent
study controller separately tests actual training and native selection proofs.

## Executed checks

The initial new-mode run failed because `budget_fit` was not accepted by the
existing API. After implementation, **59 component tests passed**: all 44
existing default/prefix cases and 15 new parameterized cases. Actual synthetic
25/100/200/400-round boosters have distinct stored native bytes; the new mode
requires its verifier contract rather than granting a generic tree relaxation.
Checks reproduce completion-anchor rebinding during verification and selection
changes during timing, affinity restoration and report publication, plus an
unplanned extra trial before final publication. Encoder/LR
byte mismatches, missing proof, wrong routes/identities/paths, exclusive modes and
protected outputs are rejected. These are software-contract checks, not real-data
selection results or component capacity measurements.
