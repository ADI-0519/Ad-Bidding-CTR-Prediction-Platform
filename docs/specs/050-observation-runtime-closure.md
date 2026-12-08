# Spec 050: close observation runtime before untimed postprocessing

Status: prospective runtime repair, 2026-12-08. The interrupted Spec 048 generation and its original files remain unchanged. This is a new runtime generation, not a repair of its failed observations or a completion of that campaign.

## Observed ordering and scope

The existing benchmark stops and joins its collector, then exits audit capture. That exit drains the writer, closes role streams and merges them. It next records the legacy paired end clock and performs O(n) reconciliation and summary serialization. Only after the benchmark returns does experiment supervision finish the resource observer and stop/reap model workers. Thus resource sampling includes untimed merge and reconciliation, while workers remain alive. Saved post-drain errors motivate separating these phases; they do not prove the cause of earlier in-window Kafka timeouts, unsent inputs, unresolved deliveries or the later interruption.

This increment changes lifecycle and capture boundaries only. It does not alter model predictions, calibration, features, source replay, measurement duration, original drain, TTL, offered rate, inference threads, CPU allowances, arrival/delivery/SLO gates, lag-query deadlines, observer deadlines, writer capacity or error conservation. Original failed data must not be overwritten or retrospectively upgraded. A later clean benchmark must be a separately declared complete generation.

## Two-phase capture and supervision

1. Audit capture gains an explicit idempotent seal operation: stop admission, join its owned writer within the existing bound, close streams and enforce all existing sticky-error and queue-conservation checks. A sealed stream is not a completed merged capture.
2. Explicit finalization requires sealed capture and preserves exclusive output creation, original role spools, exact copied-byte validation and metadata/error handling. Default context-manager callers retain automatic seal plus finalization; the Kafka benchmark defers finalization.
3. After the original observation drain and collector shutdown, seal capture and invoke one optional observation-closure callback. Experiment supervision uses an idempotent cleanup helper to finish the observer, stop/reap verified owned workers and close their logs. The same helper remains in the outer finally path, including startup, capture and callback failures.
4. Only after runtime closure may merging, unchanged reconciliation and summary serialization run. Ordinary supervision failures may retain actual measurement evidence but must still produce controller failure. Fatal unjoinable actors must still reap owned workers and abort the source/study, never become recoverable successful cases.
5. Keep the legacy `paired_end` location after merge for existing clock-drift consumers. Add explicit observation-end, capture-sealed and postprocessing-start/end clocks and their scope. None changes the declared measurement or original drain deadline. No new public tuning controls are required.

## Source ownership and hard admission cutoff

Own the source producer and collector consumer from creation through every setup and runtime failure. The pinned producer `close()` API has no timeout argument and flushes delivery callbacks. Run **close only** in an owned teardown actor with a ten-second join bound; a surviving actor is fatal, not silently detached for a following case. The same bound covers an unstarted consumer's close, whose successful return is `None`, not the producer's `True`. No purge operation is used: inspection of the exact pinned SDK's C implementation found that purge holds the GIL and `blocking=False` does not set its native nonblocking flag, which would defeat a Python thread's timeout guarantee.[^sdk-close] Record closure failures and preserve the original exception.

Latch source callback admission before teardown. Delivery callbacks after the original drain or after admission closes must not modify original ACK counters or write into timed traces; retain bounded diagnostic counts separately. Likewise, exclude collector results actually observed after the declared drain deadline, retaining an explicit count. These diagnostics do not relabel unknown ACKs, resolve missing outcomes, extend drain or erase earlier capture/monitor errors. Preserve the exact half-open measurement window and existing latency/accounting arithmetic.

## Required red/green evidence

Use deterministic fake clocks and lifecycle/transport doubles, no real broker or performance inference:

- A deferred trace seals all accepted frames without a merged file; finalization conserves exact bytes; failures/rejections remain invalid and cannot be finalized cleanly.
- An observation-closure callback runs after collector/producer closure and capture seal, before merge and summary; existing default context callers remain compatible.
- A merge that advances a fake clock leaves observation-end unchanged while the legacy paired-end retains its after-merge definition.
- Producer-close delivery callbacks cannot mutate original ACK fields or timed trace counts. A collector poll crossing the original drain cannot contribute a result.
- Observer failure, producer failure and capture failure cannot skip worker cleanup; ordinary observer closure failure can preserve a real measurement summary but cannot publish a successful experiment.
- Unjoinable source/audit/observer actors remain process-fatal, with original fatal exceptions preserved across fallible cleanup and reporting.
- A collector that cannot join preserves an existing fatal/interrupt by identity and adds a cleanup note; with an ordinary primary failure it raises a fatal cleanup exception with that original failure as its explicit cause. A thread-mode resource observer that cannot join is also fatal, at the unchanged six-second bound; recoverable sampling errors remain ordinary invalid evidence.
- Fatal metadata/reporting errors promote ordinary application/merge failures, retaining the original cause; they cannot turn an existing fatal/interrupt into an ordinary case or replace its identity. Both the default context path and deferred finalization obey this precedence.

Record actual failing tests before patching behavior, then rerun the same tests and existing lifecycle/capture/accounting checks. A focused independent review must inspect exception precedence, repeated cleanup, failure preservation and all unchanged validity gates before any newly declared load run.

### Recorded focused validation

The initial six closure/cutoff regressions failed before behavior changes. Review then reproduced collector interruption replacement, missing ordinary failure cause, the recoverable thread-observer timeout, and swallowed metadata interrupts before the corresponding repairs. After those repairs, the focused trace/benchmark/experiment/resource-observer command excluding the existing `BenchmarkHarnessTests` training fixture returned **143 passed, 18 deselected, 178 subtests passed** in 3.66 seconds. Selected-file Ruff checks and `git diff --check` passed. These deterministic lifecycle checks are not broker/load or model-quality evidence; the existing tiny-training harness and broader checks remain deferred until the separately running broker-only component study closes.

[^sdk-close]: Confluent Kafka Python **v2.16.2**, the locked runtime and declared minimum: [Producer close and purge implementations](https://github.com/confluentinc/confluent-kafka-python/blob/v2.16.2/src/confluent_kafka/src/Producer.c#L526) show close using `CallState_begin`, flushing outstanding delivery callbacks and destroying the native handle, while purge's separate implementation lacks that wrapper and tests `blocking` to set `RD_KAFKA_PURGE_F_NON_BLOCKING`. [CallState implementation](https://github.com/confluentinc/confluent-kafka-python/blob/v2.16.2/src/confluent_kafka/src/confluent_kafka.c#L3278) releases/reacquires the GIL. [Consumer close](https://github.com/confluentinc/confluent-kafka-python/blob/v2.16.2/src/confluent_kafka/src/Consumer.c#L1274) likewise wraps native close/destruction in `CallState` and returns `None`. These inspected source facts support close-only bounded ownership; they are not a claim that native close itself has a timeout.
