# Spec 034: sealed expanded ML experiment

The user's 2026-12-06 instruction explicitly advances offline ML evaluation now.
This overrides the earlier serving-first execution order, not the pinned sample,
split dates, trial grid, CPU budget or prohibition on transferring throughput.

## Three stages

1. Prepare immutable role files from the sampled canonical corpus using the
   shared strict parser. Validate exact manifest day/shard/count membership,
   global unique identities, chronology, provenance checksum and protocol hash.
   Preparation can mechanically validate labels; it never computes or exposes
   test outcome summaries. Write original bytes and hashes for all four roles.
2. Fit reads only fit/tune/calibration role files. Shared development-only training
   selects the three LR and twelve XGBoost trials by tune loss, then calibrates
   the selected booster on the separate calibration day. Record each successful
   trial before proceeding. Export the native bundle and check offline/API parity
   on calibration examples. Seal bundle/protocol/data/code hashes in selection.json.
   Never rewrite the frozen selection using final metrics.
3. Evaluation validates that seal before opening test records. A single exclusive
   claim inside the prepared generation prevents accidental repeated final-test
   evaluation, even with another output path. Failed evaluation attempts retain
   the claim and failure evidence; there is no automatic reset or retuning.
   Hash-check future data, validate identity/day/shard/count membership, predict
   with the shared frozen ModelBundle, and publish temporal metrics/paired analysis.

All outputs refuse overwrite. Invalid/mutated seals, wrong role data, changed
protocol/code/bundle and duplicate/overlapping identities fail closed. Data and
model artifacts remain ignored; reports include exact provenance. Held-out feature
transforms use only the fitted encoder. Cluster intervals are conditional on six
selected future shards, not population or broad temporal-generalisation evidence.

## Acceptance

Small local data tests cover stage transitions, counts and split membership,
mutated provenance/role files, no test-file access while fitting, a seal existing
before final-file access, repeated evaluation refusal and genuine bundle/API
prediction parity. No unit test downloads real data. Execute the declared real
800k-row experiment separately after code/tests/protocol freeze, preserving all
trial outcomes and incomplete attempts. No compulsory model win or 12% target.
