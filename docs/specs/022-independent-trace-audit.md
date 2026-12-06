# Spec 022: independent streaming trace recount

Status: specified. This optional Node.js tool is outside the frozen Python benchmark kernel.

## Interface and scope

`node scripts/audit-trace.mjs --trace observations.jsonl --summary experiment.json [--max-events 2000000]` streams the recorded source, acknowledgment and result lines and prints one JSON audit report. It uses Node built-ins only. Exit zero means the independently derived counters/quantiles agree with the frozen Python summary and structural checks pass; nonzero means mismatch or unsupported/malformed input.

This is an independent normal-benchmark evidence check, not a replacement for the Python fault-reconciliation contract, provenance authentication, a new load test, or a capacity certificate. An experiment whose resource-monitor gate failed can have perfectly matching delivery counters.

## Requirements

- **STREAM-1:** Process JSONL incrementally with bounded O(N) per-identity state. Bound unique event identities by a positive configurable maximum of two million. Do not load the multi-gigabyte trace into one string. Fail rather than silently sample when a bound is exceeded.
- **ORDER-1:** Derive state from trace lines, not expected summary counters. Handle source/results/ACK records in any order. Retain warm-up identities for validation but exclude them from measured populations. A repeated source ID is an integrity error. Report repeated score/ACK/expiry deliveries explicitly; never count repeated scores as extra useful predictions.
- **ID-1:** Match own-run results to recorded source IDs and the declared bundle. Report own-run outputs or ACKs without a source record as unknown identities. Foreign-run results are excluded and counted. Reject conflicting probabilities for one score. Do not silently mix unrelated model results.
- **TIME-1:** Require safe, nonnegative JavaScript integer values for all used monotonic timestamps and TTL/duration integers. Reject values beyond `Number.MAX_SAFE_INTEGER` before subtraction. Validate the declared half-open measurement window. Nanosecond epoch values may exceed JavaScript's safe integer range: this auditor deliberately does not validate their exact integer precision or original-epoch-deadline equality.
- **COUNT-1:** Independently reconstruct measured scheduled/attempted/sent/input-ACK counts, send/producer errors, unique scored/expired/invalid outcomes, duplicates, mixed outcomes, missing acknowledged outputs and unknown acknowledgments. No result is accepted merely because the expected summary lists it.
- **METRIC-1:** Compute collector-observed source-monotonic latency, inclusive original TTL success, nearest-rank p50/p95/p99 over unique scored outcomes, and measured-cohort window goodput. Preserve the frozen kernel's warm-up, drain and half-open-window rules. Empty quantiles are null. Compare derived values and exact identity sets with expected Python fields; report every mismatch. Float comparisons use a declared tiny absolute tolerance, not a changed performance gate.
- **FORMAT-1:** Support source/input_ack/result and ignorable gc_pause lines. Validate decoded result JSON/base64 and finite probabilities. Unknown record kinds or unsafe time values fail explicitly. Print JSON diagnostics and a nonzero exit code on failure, without emitting unrelated process information.

## Acceptance

Tiny subprocess tests verify a valid out-of-order trace with a warm-up record, scored and expired outcomes; altered expected summaries; duplicate source/output records; unknown/wrong-bundle results; unsafe monotonic values; and a configurable identity bound. Tests skip explicitly if Node.js is unavailable. A separately recorded invocation audits the actual 2.12 GB soak trace; fixture tests are not throughput evidence.
