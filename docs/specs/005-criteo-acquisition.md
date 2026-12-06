# Spec 005: bounded official Criteo acquisition

Status: implemented and tested for an initial real-data pilot, not a representative
full-dataset benchmark. Public data is downloaded only when the caller invokes
acquisition; unit tests use tiny local Parquet files.

## Source and interpretation

Use the author-hosted [Criteo Click Logs release](https://huggingface.co/datasets/criteo/CriteoClickLogs)
linked by [Criteo AI Lab](https://ailab.criteo.com/download-criteo-1tb-click-logs-dataset/).
Pin revision `e11d69ae913b16cdd7387706a2133def0fdc6ced` and one explicitly named
Parquet shard from each of 2015-02-15, 16, 17 and 18. The four shards total
189,024,286 bytes (approximately 180 MiB), not the entire dataset.

The repository declares CC-BY-NC-SA-4.0. Record this separately from the code
licence. Original class-dependent subsampling means probabilities concern the
sampled domain. Anonymous columns do not establish real auction economics.

Partition labels provide the author's day grouping; their identity with original
calendar dates is not independently verified. The Parquet conversion does not
prove within-day order. Set `event_time` to that partition's midnight UTC and declare
`time_resolution=day`. This is a coarse grouping timestamp, not a fabricated
request arrival time. The pilot selects the first N rows in the named shard of
each day; this is deterministic, label-independent **convenience sampling**, not
a representative random sample of the entire day.

## Requirements

- ACQ-1: `acquire_criteo(output_dir, rows_per_day=10000) -> Path` rejects booleans,
  non-integers, zero and negative limits before performing network operations.
- ACQ-2: Download only the four pinned HTTPS shard URLs into an output-local raw
  cache. Stream downloads to a temporary file; reject byte length or SHA256
  mismatches. Never trust cached files merely because they exist. Do not replace
  an existing canonical output when acquisition fails.
- ACQ-3: Stream Parquet batches; require exactly the label, 13 integer and 26
  categorical source columns needed by the adapter (additional columns allowed).
  Reject invalid binary labels, non-finite numeric inputs and shards with fewer
  than the requested rows. Preserve missing feature values as null.
- ACQ-4: Emit UTF-8 canonical JSONL records with `event_id`, `event_time`, `label`
  and `features`. Features contain precisely `I1` through `I13` and `C1` through
  `C26`, never label/outcome/date. Event identity includes source day, shard and
  original zero-based row number; identities do not depend on requested limit.
- ACQ-5: Publish the canonical JSONL only after all shards validate, then publish
  `provenance.json` last as the completion seal. This is not a two-file atomic
  transaction. Record source/revision/licence, original feature names,
  per-shard size/hash, day mapping, selection policy, time resolution, row counts,
  canonical checksum and caveats. A completed generation is immutable: matching
  revision and row limit may be reused only after checking canonical checksum and
  all pinned raw cache files. A changed configuration raises `FileExistsError`;
  use a new output directory. Exactly one of canonical/provenance existing means
  an incomplete generation and raises `ValueError`, without silent repair.
- ACQ-6: Unit tests exercise local file acquisition, checksum/length corruption,
  cache reuse, schema/label errors, row limit validation, coarse chronology and
  event identity. No network is needed for acceptance tests.

Only one acquisition caller may own an output directory. Concurrent writers are
unsupported. Readers must verify the completion seal's canonical checksum before
training; a process failure between publication steps must not become accepted
provenance. The CLI performs this verification independently.

The canonical output may be consumed by the separate data audit/training
increment. This acquisition does not itself train a model, establish predictive
quality, generate realistic arrival timing or prove throughput.
