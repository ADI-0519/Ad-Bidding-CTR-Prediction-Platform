# Spec 029: bounded manifest-driven Criteo sampling

Status: acquisition infrastructure only. This code-only phase does not download
the follow-up corpus, inspect future labels, train models or replace the earlier
pilot. Execution follows the project's serving-stability research sequence; this
is phase ordering, not a new permission requirement.

## Contract

- SAMPLE-1: `sample_manifest(manifest_path, output_dir,
  max_source_bytes=1_000_000_000) -> Path` validates a version-1 manifest before
  any source/cache access. Source and revision must match the existing pinned
  official Criteo adapter. Days are valid, unique and chronological; source paths
  match their day and a safe Parquet filename, with no traversal or URL suffixes.
  Source hashes and row seeds are lowercase SHA256 values. Sizes/counts are
  positive integers, not booleans. Declared byte/row totals must equal the selected
  shards exactly and fit the explicit byte budget (inclusive).
- SAMPLE-2: Use the frozen algorithm exactly: for each named shard, take
  `sorted(random.Random(int(row_seed_sha256,16)).sample(range(source_rows),N))`.
  No label-based selection, prefix substitution, insufficient-shard replacement,
  or data-driven seed changes. Fewer than N source rows raises a visible failure.
- SAMPLE-3: Reuse the existing `Shard`, raw cache/checksum helpers,
  `SOURCE_COLUMNS` and canonical row conversion; do not create a second feature
  encoder or label validator. Iterate Arrow batches and take selected local
  indices **before** `to_pylist`. Canonical event IDs retain original source-row
  indices, never their positions in the sampled output. Day labels remain coarse
  partition dates, not invented within-day event timestamps.
- SAMPLE-4: A new output generation owns an exclusive directory. Stage canonical
  JSONL privately, publish it only after every selected shard succeeds, and write
  provenance last as the completion seal. This is not a two-file atomic
  transaction. Failed/incomplete directories remain explicit evidence and cannot
  be silently repaired or overwritten; use a fresh generation.
- SAMPLE-5: Provenance retains the original manifest and its byte-level SHA256,
  pinned source/row counts, source hashes, selected-index hashes, sampler version,
  Python version, total rows, canonical checksum, source licence and sampling
  limitations. A complete existing generation is reused only with the exact same
  manifest, valid canonical checksum and verified raw source cache. Missing or
  corrupted files fail closed. Reuse never downloads a missing cache file.
- SAMPLE-6: Unit tests use tiny locally generated Parquet files and mocked public
  source reads. No real follow-up feature rows, future-test labels or network
  dataset transfers occur. Tests cover deterministic non-prefix subsets, exact
  original IDs, unique identities, canonical/null parity, inclusive budgets,
  unsafe/incoherent manifests, insufficient rows, corrupt sources/seals and bad
  selected labels.

The manifest selects the source population; uniform row sampling is only within
each named shard. It does not establish representativeness of a whole day or the
release. Original class-dependent subsampling still limits calibration claims.
This increment contains no CLI, tuning, quality selection or training controller.
