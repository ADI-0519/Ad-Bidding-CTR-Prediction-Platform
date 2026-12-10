# Spec 066: explicit frozen-parent prefix cost contract

Status: implemented and validated; the separately authorized fixed-profile
component completed all 90 blocks. See the [results](../results/MODEL_SIZE_FRONTIER.md).

## Preserve the existing component

Extend the existing `benchmark_calibration_bundles` API with optional
`prefix_parent: Path | None = None`. No new benchmark engine or inference code.
The default `None` retains exact common encoder/native-tree/LR bytes, all current
failure/publication guards, scheduling, budgets and CPU-placement semantics.
Read each initial raw manifest once within a 64 KiB bound before the loader;
derive its raw seal and canonical bundle identity from those same bytes. Verify
that raw seal immediately after loading rather than pairing an old loaded model
with a freshly hashed, concurrently edited manifest.

With an explicitly supplied parent, require common encoder and **newly selected
LR** bytes across all cases. Parent LR coefficients may differ: they are not
silently substituted for the new development-only selected baseline. Verify each
case using the shared prefix-derivation verifier: checksum-verified parent/case,
parent identity and encoder, and actual stored native UBJ equality with the
declared slice of the sealed parent. Report strings alone are insufficient.

Each XGBoost case must use the calibrated public `xgboost` route and have actual
map method `raw` or `sigmoid`. Require `prefixNNN_method` case names to agree with
verified rounds/methods; require a raw/sigmoid pair for every provided prefix.
The study protocol fixes 25/100/200/400; the utility supports tiny physical parent
models in tests without pretending they have 400 trees. No duplicate XGBoost
prefix/method cases. All cases share the same new-LR selection seal.

The only LR route is named `logistic_regression`, with the same bundle identity
as the verified full-parent raw case. Reject a smaller-tree or sigmoid alias and
raw-predictor bypass of a sigmoid map. Every case still calls the single
`ModelBundle.predict_encoded` path on identical pre-encoded rows.

Freeze the parent artifact fingerprints and per-case verified derivation in the
plan, and check parent bytes after measurement just like candidate bytes. Output
may not be inside the parent or a candidate bundle. Restoring affinity and
publishing results must retain all original failure and intended-byte seal rules.

## Metadata and statistical limits

The separately frozen model-frontier protocol selects six untouched shards from
2015-02-28, 2015-03-01 and 2015-03-02, using seed 20261210 and 50,000 uniformly
selected distinct rows per shard. Hash complete pinned metadata before acquisition;
reject insufficient shards without replacing them after label inspection.

Primary comparison is `prefix100_sigmoid` minus `prefix400_sigmoid` held-out log
loss, with paired whole-selected-shard uncertainty; positive means 100 worse.
Paired encoded CPU-per-row ratios describe component cost, not Kafka/HTTP latency
or maximum capacity. All other prefix/calibration/LR contrasts are exploratory.
No equivalence or best-at-budget claim: these are prefixes of one fixed parent,
not independently retuned small models. Actual dates/arrivals and broad temporal
generalization are not established by the source labels.

Component settings are fixed before data access: nine cases, CPU zero as an
available nonexclusive single-logical-CPU allowance, seed 20261210, five complete
blocks, 2,000 measured calls and twenty warm-ups, batches one and 64. Only old
calibration-day-19 features enter the cost component. No test-feature preflight.

## Acceptance

Run old default-contract tests unchanged. Add tiny real parent/prefix bundles
with different common LR bytes and verify acceptance only in explicit prefix
mode. Reject wrong actual native slices despite valid checksums/report strings,
wrong parent/map/case identities, mismatched new LR bytes and incorrect LR alias.
No real fitting, fresh-record acquisition, evaluation or timing until the entire
source/config protocol is frozen and validated by the execution controller.
