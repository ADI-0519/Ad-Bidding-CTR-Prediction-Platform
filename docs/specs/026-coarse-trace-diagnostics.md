# Spec 026: exact-integer failure-cohort diagnostics

## Purpose

Explain measured misses before selecting a systems treatment. This is retrospective
analysis, not a substitute for the independent recount or a new capacity result.

## Contract

- Stream the benchmark JSONL twice: first retain bounded source identities, then
  decode results with the existing strict wire decoder. Python integer epoch
  subtraction must not round through floating-point nanosecond timestamps.
- Accept at most two million source identities and ten times that many trace lines.
  Reject duplicate sources, duplicate own-run results, unknown own-run identities,
  changed bundle/deadline, malformed base64 and negative coarse spans. This tool
  deliberately rejects retry/fault traces rather than silently choosing an attempt.
- Keep warm-up identities for validation, but report only actually sent measured
  events. Report missing outcomes separately; an unresolved event has no invented
  latency. Invalid/expired outcomes remain failures.
- Classify scored results as timely/late using the original source/collector
  monotonic clocks and inclusive TTL, exactly as the benchmark does. Separately
  count epoch-deadline comparisons and their disagreement with monotonic timing.
- For each cohort report counts, mean and nearest-rank p50/p95/p99 for emission to
  worker receipt, worker residence, result-built to collector observation, and
  source scheduling lateness. Count expiries already expired at receipt and late
  scores whose result was built before the epoch deadline.
- Epoch spans are coarse boundaries, not pure broker/network or native inference
  latency. Result completion precedes serialization/enqueue/delivery; worker receipt
  follows `consume`. Cross-clock uncertainty remains. Never add stage percentiles.
- Publish trace/summary SHA256, clock scope and analysis version. Refuse to overwrite
  the report. No edits to historical experiment summaries or control-validity flags.

## Acceptance

Tiny real-wire fixtures cover out-of-order source/result lines, exact nanosecond
epoch boundaries beyond JavaScript safe integers, warm-up exclusion, duplicate and
unknown identities, wrong deadline, negative spans, unsent/unresolved events and
identity bounds. Execute the actual prior soak as a separate retrospective report.
