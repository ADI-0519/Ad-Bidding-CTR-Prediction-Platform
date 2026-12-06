# Spec 020: separate scoring vectorization from Kafka batching

Status: specified; implementation and study evidence recorded separately. Date: 2026-12-06.

## Motivation and scope

Changing Kafka batch size from one to 64 also changes output acknowledgement and input commit amortization. That comparison cannot attribute its entire effect to native vector inference. Add an explicit scoring control while keeping the consumer batch, output publication and commit boundary fixed.

## Requirements

- **MODE-1:** Append `scoring_mode` to `WorkerConfig`, accepting exactly `"vectorized"` (default) or `"per_record"`. Existing configurations retain their behaviour. Reject unsupported modes before consuming work.
- **SCORE-1:** Validate/isolate the delivered batch and determine eligible unexpired jobs once, identically for both modes. Vectorized mode predicts that complete eligible list in one call. Per-record mode predicts each eligible row as a singleton using the same already-loaded bundle and feature transform; no reload, retraining, artificial sleeps or connection changes.
- **SCORE-2:** Both modes share one prediction, output-shape/range validation, timer and result-emission implementation. Do not duplicate model scoring logic. Results remain ordered by consumed position and preserve probabilities and identities.
- **TIME-1:** `scoring_ns` remains combined feature transformation, inference and existing output-array conversion duration, not native-only model time. Vectorized results share the eligible-group duration and report its size. Per-record results report their own singleton duration and `batch_size=1`. Collector observation still determines deadline validity; this control does not reset deadlines.
- **ACK-1:** Consumer batch size, producer callback/flush budget, all-output acknowledgement gate and synchronous safe-prefix commit remain unchanged. Both modes publish once per consumed disposition and commit once per delivered batch after all acknowledgements. Fault hooks and at-least-once semantics are unchanged.

## Acceptance

For the same delivered two-record Kafka batch, assert one vector call versus two singleton calls; identical ordered probabilities, identities and committed offsets; one publication flush and one commit in either mode. Supplied timer values verify per-group duration metadata and singleton versus vector batch sizes. Unsupported modes fail. Existing poison, expiry, output failure and crash-before-commit tests remain required.

These acceptance tests establish the control's semantics, not a performance improvement. Formal attribution requires a fixed Kafka-batch comparison between modes with the same model, worker count, CPU budget, arrival trace and durability settings. Earlier pilot source versions remain separate evidence.
