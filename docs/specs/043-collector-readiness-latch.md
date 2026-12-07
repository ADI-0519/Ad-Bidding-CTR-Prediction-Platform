# Spec 043: stop querying collector assignment after readiness

Status: deterministic acceptance tests precede the production change. Date: 2026-12-07.

## Observed redundant work

The existing collector calls `consumer.assignment()` after every poll and sets the readiness event whenever that result is nonempty. The event is already a one-way startup latch: it is never cleared, and the source waits for it only before beginning the replay. Repeated assignment queries and readiness-event notifications cannot make that existing handshake more ready. This is a concrete redundant call path, not proof that it caused the observed scheduling stalls.

## Narrow contract

- **READY-1:** Keep polling and querying assignment until the first nonempty assignment. Empty results must not admit the source early. Preserve the existing readiness timeout and collector-startup failure behavior.
- **READY-2:** Once readiness is set, do not query assignment or set readiness again during ordinary result consumption, empty polls or the bounded drain. Keep the event latched across any later assignment change, as it already was; this increment does not add a new rebalance/admission policy.
- **UNCHANGED-1:** Keep result timestamps at the existing observation point and preserve payloads, validation, logging paths, audit modes, source pacing, queue bounds, deadlines, metrics, gates and cleanup. No Kafka worker/model behavior changes.

## Acceptance and interpretation

[Lifecycle tests](../../tests/test_benchmark.py) use the existing controlled backend with a counted assignment wrapper. A successful assigned startup must query exactly once despite subsequent result/drain polls. A startup sequence of two empty assignments and then a nonempty assignment must query exactly three times, never publish before the nonempty answer, and still reconcile and close normally. Queue/Event handshakes and watchdogs establish order; no performance timing assertions or real broker are involved.

Runtime attribution remains separate. Inspecting bindings or removing a redundant call does not establish its actual wall/CPU/GIL cost under the relevant broker. Any native component diagnostic must retain its own configuration and timings before considering another full-pipeline run. No source-fidelity or SLO failure is weakened by this change.
