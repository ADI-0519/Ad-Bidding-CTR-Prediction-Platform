# Spec 069: configuration selection at fixed boosting budgets

Status: prospective implementation; no new records or real study authorized by
this document alone. The prior single-parent prefix study remains unchanged.

## Research estimand and fixed development procedure

Tune a distinct configuration at each exact boosting budget 25/100/200/400,
instead of truncating one globally selected configuration. Use identical old
fit/tune/calibration roles 15-17/18/19, one frozen hashed encoder, and the already
selected expanded LR coefficients. No additional LR fit, feature search, data
augmentation or final-label selection occurs.

Train twelve fixed-parameter 400-round `gbtree` trajectories: ascending depth
2/4/6 crossed with ascending eta .05/.1/.2/.3, child weight five. Preserve the
existing binary-logistic/hist/subsample/column-sample/L2 defaults, one native
thread, original tree seed 20261206, no checkpoint continuation, no learning-rate
scheduler and no early stopping. Materialize all four prefixes of every training
trajectory and score them on tune18. Each budget selects its own lowest raw tune
log loss; exact ties keep the first declared configuration. Record all twelve
training receipts and all 48 validation scores. A failure or exhausted cumulative
1800-process-CPU-second budget publishes no partial-grid winner.

This deliberately shares trajectories across budgets. It is independently tuned
configuration selection within a fixed grid, not 48 independent training runs,
training-seed replication, a global optimum or four independent model samples.
The actual standalone fixed-round/prefix equivalence is checked on tiny genuine
models in the pinned runtime. Higher learning rates give short budgets a declared
development search; their inclusion is not evidence of a benefit.

Fit one fixed sigmoid per selected budget on the same old19 calibration rows.
Retain raw and sigmoid estimates for every budget, plus the same frozen LR
baseline: nine estimators. Primary confirmation contrast is 100-sigmoid minus
400-sigmoid paired log loss; positive means the smaller model is worse. No
noninferiority margin, equivalence or required optimisation gain is declared.
Report stored bytes and tree/node/leaf counts as well as rounds: depth varies,
so equal round counts are not equal compute or storage budgets.

## Shared implementation

`fit_budget_boosters` accepts finite matching CSR fit/tune inputs and binary
integer labels with both classes, a bounded parameter grid and strictly ordered
positive budgets. It shares grid/input validation, trial receipts, CPU callback
and base parameters with the existing trainer. It returns twelve full native
trajectories, per-budget winner indices and completed receipts; no scorer or
feature transform is duplicated. Legacy training constructor/early stopping and
selected coefficients remain unchanged.

`export_budget_bundle` uses the shared atomic numeric bundle publisher. It stores
an actual selected trajectory prefix, the exact reference encoder, common frozen
LR coefficients and a raw/sigmoid map. Metadata names the encoder-only reference,
full trajectory hash, trial receipt hash, LR-selection hash and exact budget.
It never pretends that the new trees derive from the old selected parent.
`verify_budget_derivation` checks native bytes against the supplied saved full
trajectory, not merely metadata. Preserve every full trajectory for that audit.

A thin stage controller reuses existing role, immutable stage, source/runtime,
acquisition-claim, metric and chunked prediction helpers. It checks exact file
inventory, the 48-score selection rule and all native prefix proofs before
sealing fit and before confirmation acquisition. The previously selected LR
baseline is validated against its original immutable stage/selection/numeric
seals without requiring its historical source to equal the new study source.

## Fresh confirmation

Metadata-only declaration will select two named shards from each of previously
unused source labels 3-5 March, 50,000 rows per shard, before record acquisition.
Require one exclusive confirmation claim before its lazy acquisition callback;
a failed claim is consumed. Report all nine pooled/per-label/per-shard metrics
and the shared 2000-draw selected-whole-shard uncertainty. Six shards across
three release partition labels are not independent temporal replications or
population CTR evidence. Source labels are not verified original timestamps.

Actual manifest paths/checksums, new protocol and explicit run authorization are
required before accessing any new rows. Reproducing old 20-February-to-2-March
results does not supply new confirmation. Serving and quality stages have
different completion boundaries; no timed job may overlap fitting or tests.

## Acceptance before data access

- Native low-round fits match the corresponding full-trajectory prefixes.
- Every declared budget selects separately, including differing winners/ties.
- All twelve trials complete; a final-trial/budget failure returns no winner.
- Bad encoded inputs/grid/budgets fail before native training.
- Saved raw/sigmoid bundles agree with native selected prefixes and fixed LR.
- Consistently rehashed wrong model/round/trial metadata is rejected.
- Default prefix-study inference and legacy training remain compatible.
- Controller source/runtime/inventory changes fail before claim/acquisition;
  confirmation reads once and uses four native passes plus one LR pass per chunk.
