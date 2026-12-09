# Spec 060: sealed fixed-base calibration study

Status: implemented with synthetic/actual-tiny-model checks; broader validation
and real-data execution are separate, not implied by this specification.

## Stage boundary

The fixed-base study has three explicit APIs: fit, select, and confirm. The fit
stage reads only the historical calibration role and the new calibration role.
It verifies the historical prepared-role and selected-model anchors using metadata,
without opening old fitting, tuning or test records. The six fixed calibration
fits use equal recent/pooled budgets; all seven candidate bundles are sealed
before selection access. Native margins are computed once per encoded chunk and
shared by every map. Frozen LR and the historical sigmoid remain comparators.

Selection and confirmation accept either a prepared role path or an acquisition
callback, never both. Before calling the callback or hashing/opening the role
file, verify all earlier artifact, protocol, code and runtime seals, then create
an exclusive access claim. Claims survive failed acquisition/evaluation and block
another attempt with a different output path. The real execution uses callbacks
so claims precede source-row canonicalization, not just the final metric call.

## Protocol and data integrity

The frozen protocol names the exact sampler-compatible manifest for each new
role and its hash. Relative manifest paths resolve from the protocol directory.
Each role manifest must match the corresponding selection subview of the full
frozen sampling manifest, source/revision/seed and intended counts/bytes. Use the
existing sampler validator rather than inventing another source-path grammar.

Acquired canonical provenance must match that manifest and canonical-file hash.
The canonical loader uses the shared record parser and source-identity validator,
rejecting duplicate or misplaced identities, wrong shard/role counts and changed
bytes between hashing and parsing. No labels determine row selection. Historical
and new pooled halves use the declared SHA256 identity order, retaining source
order after selection, with no class rebalancing.

## Seals and selection

Fit exactly the declared sigmoid/isotonic/beta family in recent then pooled order.
Raw is one shared non-fitted map. Record each attempt, map and process-CPU cost;
nonconvergence or exceeding the frozen cumulative CPU budget aborts the complete
comparison without fallback/retry. Candidate exports retain the exact encoder,
booster and LR bytes. Verify reload, singleton/batch/encoded and API parity on
calibration examples, not confirmation features.

Select the minimum selection-partition float64 log loss using the frozen candidate
order for exact ties (raw first). Seal all candidates and the deployment decision
before confirmation. Confirmation reports all declared candidates plus historical
sigmoid/LR, using the shared temporal metric/paired whole-shard implementation.
The predeclared primary contrast is selected-minus-raw; other method/window
comparisons remain secondary/descriptive. A raw winner is a legitimate outcome,
not evidence of equivalence or a reason to retune.

## Required checks

Meaningful tiny actual-model fixtures must show that fitting cannot open later
roles, candidate integrity is checked before selection acquisition, the exclusive
claim precedes confirmation hashing/callback, failed final access is consumed,
stale/tampered seals fail closed, duplicate or wrong-role source IDs are rejected,
fixed six-fit accounting and deterministic tie order are preserved, and a complete
three-stage study uses the existing metrics. Tests are not research results.

Independent review additionally reproduced two pre-access seal defects: a missing
native bundle file could be omitted by a permissive directory scan, and metadata
could be changed between hashing and parsing. The implementation now requires
the exact seven-bundle/trial inventory and verifies every manifested file before
publication and later acquisition. Protocol/stage/map metadata are parsed from
the same bounded bytes whose hash was checked. Regressions cover both defects,
including a map changed after inventory verification. Artifact verification reads
hashes/maps rather than loading seven duplicate native models.
