# Spec 002: canonical data audit and chronological splits

Status: implemented and tested; runtime evidence is recorded in [development progress](../DEVELOPMENT.md).

## Purpose and scope

Read a small, already-permitted canonical JSONL dataset into explicit chronological splits and produce an auditable manifest. This is not a dataset downloader, an iPinYou adapter, a trained model or proof that source features are available at prediction time. The source adapter must separately allowlist legitimate request-time features.

Public API: `Record(event_id, event_time, label, features)`, `SplitPlan(fit_start, tune_start, calibrate_start, test_start, test_end)`, `Dataset(splits, manifest)`, `parse_timestamp(value)`, `validate_feature_names(names)`, `validate_splits(splits)`, and `load_dataset(path, plan)` in the data module. SplitPlan accepts canonical timestamp strings; Record stores timezone-aware UTC datetimes. The loader uses only the Python standard library.

## Normative requirements

- **DATA-1:** Each nonblank UTF-8 JSONL line is one object with exactly `event_id`, `event_time`, `label`, and `features`. Blank lines, duplicate JSON keys, malformed JSON and nonstandard NaN/Infinity literals fail. Errors identify the source line. A trailing newline is allowed.
- **DATA-2:** Event IDs are nonblank strings, preserved exactly, and unique throughout the file. The file must be nonempty. Rows must have nondecreasing event times; equal times are allowed.
- **DATA-3:** Direct Record construction enforces the same ID, binary-label and feature invariants as file loading. Its datetime must be UTC-aware, not naive or a nonzero offset. Copy/normalize the supplied feature dictionary so mutation of the caller's original dictionary cannot change a record.
- **TIME-1:** Timestamps use exactly `YYYY-MM-DDTHH:MM:SS[.fraction]Z`, with one to six fractional digits when present, and must denote a real calendar instant. Reject naive times, offsets, date-only strings and silently truncated higher precision. Parse as UTC-aware datetime objects.
- **SPLIT-1:** The five boundaries must be strictly increasing. Splits are half-open intervals: fit `[fit_start,tune_start)`, tune `[tune_start,calibrate_start)`, calibrate `[calibrate_start,test_start)`, test `[test_start,test_end)`. Any outside-range row fails rather than being silently omitted.
- **SPLIT-2:** Every split must contain at least one record. A single-class split is valid audit output; training must separately check class support. No shuffling, stratification or outcome-dependent allocation is performed.
- **SPLIT-3:** The public split validator requires exactly four nonempty record lists, unique IDs across all splits, nondecreasing times within each split, and strictly separated split times (`max(previous) < min(next)`). This is shared by loader and public training entry points, rather than trusting callers to have used the loader. Equal-time records may not be divided between two chronological splits.
- **LABEL-1:** Labels are integer 0 or 1, never booleans, strings or floating-point values. Labels remain separate from the feature dictionary.
- **FEATURE-1:** Features are a nonempty object with nonblank string names. Values are strings, finite numbers or null; booleans, containers and nonfinite numbers fail. Numeric values are normalized to Python floats.
- **FEATURE-2:** Case-insensitive, whitespace-trimmed feature names `label`, `click`, `target`, `payprice`, `bidprice`, `logtype`, and `conversion` are forbidden. A shared public name validator lets inference encoders enforce this without copying the blacklist. This blacklist prevents direct obvious leakage, not all semantic leakage: legitimate request-time source features still require an adapter allowlist. No automatic feature extraction from record metadata is performed.
- **AUDIT-1:** The manifest contains `input_sha256`, `byte_count`, `record_count`, `split_boundaries`, and per-split `count`, `positive_count`, `min_event_time`, and `max_event_time`. It is JSON-serializable. Hash exactly the original bytes consumed during validation, including line endings, not reserialized records. Emit no feature values into the manifest.
- **AUDIT-2:** Invalid data fails closed with an informative ValueError; no partial Dataset is returned. Input I/O errors retain their ordinary exception types. Splitting is deterministic for the same bytes and boundaries.

## Acceptance and limitations

Acceptance tests cover each boundary, exact bytes/checksum, sorted ties, duplicate IDs/keys, invalid timestamps, labels, leakage names, feature types, unsorted/outside-range rows, empty splits and deterministic reconstruction.

This initial loader stores rows and duplicate IDs in memory: memory is O(number of records). Use a deliberately bounded source slice. A future streaming/sharded audit will require its own contract before claiming terabyte-scale ingestion. A hash and clean schema establish neither data rights nor source chronology/provenance. Test fixtures are synthetic and cannot support a predictive-quality claim.

Run the focused suite before implementation (expected missing-module failure), then after implementation. The root agent records actual interpreter, commands and outcomes in development progress and independently reviews the contract.
