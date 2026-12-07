# Spec 042: prepared immutable features for the replay source

Status: specified with acceptance tests before implementation. Date: 2026-12-07.

## Evidence and narrow hypothesis

An existing source-thread profile captured 6,000 `ScoreJob` constructions, 7,000 generic feature validations (1,000 preload plus 6,000 sends), 12,000 context validations and 6,000 job encodes. It includes startup, profiler overhead and coarse thread-CPU timing; its call counts motivate eliminating repeated immutable work but do not establish a speedup or identify the unique source-fidelity bottleneck. Source/collector GIL contention remains a hypothesis, not a proven causal explanation.

The intervention prepares the static feature JSON once per replay-corpus row. Dynamic request identity, original emission and deadline are never cached. No inference implementation, model, queue, clock domain, pacing, timestamp origin, deadline, retry, durability or validity threshold changes.

## Wire API and ownership

- **PREP-1:** Add `wire.PreparedJobFeatures(features)`. Construction uses the existing `validate_features(dict(features))` normalization and shared `canonical_json` encoder exactly once. Retain only owned immutable canonical feature bytes, not the original mapping or a mutable normalized dictionary. Expose read-only `size_bytes` for exact aggregate cache accounting. There is no public raw-JSON/byte constructor or skip-validation option.
- **PREP-2:** `.encode(identity, deadline) -> bytes` checks the prepared object's type and reuses the existing `_context` validation for every call. All run/event/bundle strings, nonnegative signed-64-bit timestamp bounds, positive TTL and expiry overflow checks remain in force. Fresh metadata can change between occurrences without revalidating/re-encoding static feature content.
- **PREP-3:** Build the dynamic header only through `canonical_json({**context, "features": None})`. Before any feature content is inserted, require exactly one structural `b'"features":null'` token; use an explicit exception, not an optimization-removable assertion. Replace it once with the prepared canonical feature object. The header's dynamic strings are escaped by the shared encoder, so quoted token text inside identity strings cannot become that structural token. Feature content is absent during the check and inserted only after it; this is not sentinel replacement over an already-complete untrusted envelope.
- **PREP-4:** Prepared output must be byte-for-byte equal to `encode_job(ScoreJob(identity, deadline, features))`, not merely JSON-equivalent. Preserve lexical field order, ASCII/Unicode escaping, integer-to-float feature normalization, negative zero, nulls and numeric representation. Reuse one final byte-length guard for both ordinary and prepared job encoding; the entire envelope is at most 1 MiB, including dynamic metadata. Keep public `ScoreJob`, `decode_job`, result contracts and worker validation unchanged.

## Separately owned replay integration

The source integration is opt-in; strict encoding remains the default and both modes are recorded as actual controls. Validate each source row against the loaded bundle using the existing row validator before the source clock, without allocating and discarding an unused encoded matrix. Prepare once per corpus row before timing. Enforce a 256 MiB total canonical-feature-byte cap and report actual prepared bytes; this bounds cached payload bytes, not all Python object overhead or total process RSS. Do not precompute complete requests or results. Original per-occurrence identities, fresh emission/deadline reads, routing keys, accounting, audit capture and gate definitions remain unchanged.

`source_encoding_mode` is an optional study-case control, defaulting to `per_record`, with choices `per_record` and `prepared`. The study freezes and forwards the effective mode. Experiment/source metadata records the actual mode explicitly. Analysis checks each run against its own case's declared/effective mode; declared mode differences are legitimate treatments and must not be equated across a pair. Missing historical actual-mode metadata is not inferred from the plan: finite metrics remain descriptive, but comparison eligibility fails.

Before another Kafka pilot, compare strict/prepared encoding in a separate unprofiled component experiment using identical 39-feature inputs and dynamic contexts, with exact byte parity. Report preparation time/cache size separately from repeated encoding CPU/wall observations and allocation observations. No timing threshold belongs in unit tests, no required positive gain is imposed, and this source-side diagnostic is not model-serving throughput or a remedy for the independently observed epoch-clock violations.

## Acceptance

[Wire tests](../../tests/test_wire.py) cover exact bytes for ordinary/adversarial strings and Unicode, float normalization/negative zero/nulls, immutable ownership after mutation of the original mapping, one preparation validation across repeated encodes, rejection of forbidden/nonfinite/boolean features and raw bytes, dynamic identity/deadline overflow and type guards, signed-integer boundaries, and full-envelope limits after identity growth. Existing strict decoding and worker/result tests remain required. These tests do not establish Kafka performance or source-fidelity acceptance.
