# Spec 001: deadline and result accounting

Status: implemented; acceptance and review evidence in [development progress](../DEVELOPMENT.md). Date: 2026-12-05.

Purpose: establish the pure accounting contract needed by the [benchmark protocol](../BENCHMARK_PROTOCOL.md). This increment is not an API, Kafka consumer, durable collector, load test or prediction model.

## Scope and API

Implement `ScoreIdentity`, `Deadline`, `Observation`, `Reconciliation`, and `reconcile` in a small dependency-free Python package. Use immutable records, explicit names and injected timestamps. No real clock reads, sleeps, I/O, global state, extensible frameworks, or runtime dependencies.

The initial package lives at the repository root so standard-library tests run without installation. Move to an installed source layout only when packaging becomes an actual requirement; the earlier proposed directory tree is not a requirement to create empty scaffolding.

## Normative requirements

- **ID-1:** A logical score is identified by `(run_id, event_id, bundle_version)`. All fields are nonblank strings; preserve their exact values. New load-replay occurrences receive new event IDs. Retries retain identity. Different requested bundles are not interchangeable successful results.
- **TIME-1:** Deadline stores original `emitted_at_ns` and positive `ttl_ns`; expiry is their sum. Values must be nonnegative integer nanoseconds in one caller-established clock domain. Reject booleans and floats as timestamps. The module does not synchronize clocks.
- **TIME-2:** `remaining_ns(at_ns)` uses the original emission, returns zero after expiry and rejects times before emission. No operation extends or resets the deadline. Zero remaining time cannot admit new work.
- **TIME-3:** A score observed at expiry is on time; expiry +1 ns is late. A timestamp represents collector/client observation, not worker scoring completion. A late valid result is eventually completed but not deadline-valid.
- **OBS-1:** A `scored` observation requires a finite Python int/float probability in [0,1], excluding booleans. An `expired` observation has no probability and cannot be observed before expiry. Neither kind may be observed before emission. Other outcomes are not implemented yet.
- **AUDIT-1:** Reconciliation rejects identity, original-deadline and bundle mismatches rather than mixing records. Invalid input raises an informative `TypeError` or `ValueError`; it is not silently dropped or counted.
- **AUDIT-2:** No observations means `pending`. Expiry-only means `expired`. Any valid scored observation means `scored`; the earliest score observation determines timeliness. Later expiry never overwrites an existing score.
- **AUDIT-3:** Repeated score records count once logically and expose the additional count as `duplicate_scores`. Expiry attempt count is retained. Mixed score/expiry outcomes are explicit. Reconciliation is independent of iteration order.
- **AUDIT-4:** Different probabilities for one logical score are an integrity error, not last-write-wins. Refuse reconciliation with `ValueError`. This is strict equality for this contract's canonical numeric record; model parity tolerances and future wire-precision rules are separate specifications.
- **AUDIT-5:** Reconciliation is a summary, not an audit store. The caller must retain observations if it needs provenance. No durable/exactly-once claim follows from these functions.

## Acceptance examples

Common request: identity `(run-1, event-1, bundle-1)`, emission 1,000 ns, TTL 100 ns.

| Case | Expected |
|---|---|
| No observations | Pending, no score, not timely |
| Score p=0.2 observed at 1,099 / 1,100 / 1,101 | On time / on time / late |
| Same score seen twice | One logical completion, one duplicate |
| Score at 1,090 then expiry at 1,110 | Scored, timely, one expiry, mixed outcomes |
| Expiry at 1,100 then score at 1,110 | Scored but late, mixed outcomes |
| Same records in reverse order | Identical summary |
| p=NaN, infinity, -0.1, 1.1 or True | Invalid observation |
| Score for another event/run/bundle or changed TTL | Reconciliation error |
| Two probabilities for the same identity | Integrity error |
| Query remaining time at 1,150 | Zero; no renewed TTL |

## Validation and completion gate

Run `python -m unittest discover -s tests -p test_accounting.py -v` from the repository root using the selected Python 3.12 interpreter. The focused test suite must fail before the implementation exists, pass after implementation, and include edge cases/invariants rather than just getters. An independent agent reviews the implementation against these requirements. Record actual results in [development progress](../DEVELOPMENT.md). Later increments have separate dependency and integration requirements; this command isolates the standard-library foundation.

Next increment is real data acquisition/audit and a reproducible baseline, not more abstractions. API and Kafka integration must later verify that their actual retries preserve this contract.
