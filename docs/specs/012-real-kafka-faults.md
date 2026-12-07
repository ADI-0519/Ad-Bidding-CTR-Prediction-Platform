# Spec 012: real-broker acceptance and crash recovery

Opt-in integration tests use a real Apache Kafka broker and genuinely trained fixture bundle. Default tests require neither broker nor downloaded data. Each integration case creates fresh namespaced topics and manual-commit consumer groups. Kafka output delivery must precede input offset commit; after an injected crash at that boundary, the same source offsets replay and duplicate outputs remain visible. Materialization through the durable store is idempotent by output position and preserves original score timing after expiry replay.

Required cases: vector score parity; valid jobs next to malformed, expired and feature-invalid jobs; exact committed next offsets; publication failure with no input commit; crash after output acknowledgement before input commit; score then replay expiry; durable store close/reopen. A single RF=1 broker proves process-recovery semantics, not replicated broker/host resilience. No mocked broker test is substituted for these cases.

Run with `CTR_KAFKA_BOOTSTRAP=localhost:9092` and `pytest -m kafka`. Actual integration evidence and environment are recorded in development progress. Fault hooks are test injection points, not distributed transactions.
