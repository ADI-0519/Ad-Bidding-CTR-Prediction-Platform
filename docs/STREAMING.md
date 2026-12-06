# Kafka streaming: run and interpret

The implemented path is **replayed feature rows → Kafka requests → XGBoost scoring workers → Kafka results**. It shares the trained bundle with the HTTP service. It is not a live ad exchange, an HTTP latency benchmark, or proof of commercial revenue improvement.

All twenty predeclared comparison trials and a separate ten-minute run have completed. The study resumed after an interruption without changing its retained controls. The [results report](results/KAFKA_STUDY.md) preserves invalid runs and the soak's failed deadline/control gates; this guide contains operational examples, not a capacity guarantee.

## 1. Prepare the model and local broker

Run commands from the repository root. Complete the [model quickstart](../README.md#quickstart) first; the examples below use its `artifacts/criteo-model` bundle. All examples need fresh output/marker paths and an unused topic prefix.

```shell
docker compose -f infra/compose.yaml up -d --wait
```

The [Compose profile](../infra/compose.yaml) pins Apache Kafka 4.4.0 by image digest. It runs one KRaft broker/controller, exposes only `127.0.0.1:9092`, uses a named `kafka-data` volume, and limits the container to two CPUs and 2 GiB memory with a 1 GiB maximum JVM heap. Topic auto-creation is disabled. This **RF=1 development topology is not highly available**; broker/container limits do not constrain the separate Python worker/source processes.

```shell
uv run --no-sync ctr-platform kafka-init --topic-prefix ctr-manual-001 --partitions 12
```

This creates exactly `ctr-manual-001.requests`, `.results` and `.dlq`. Existing names are refused. For another fresh run, replace `ctr-manual-001` consistently in every command. Stopping with `docker compose -f infra/compose.yaml down` preserves the named volume.

## 2. Manual worker, replay and optional SQL collector

Start the worker in one terminal and wait for its readiness file before publishing:

```shell
uv run --no-sync ctr-platform worker --bundle artifacts/criteo-model --topic-prefix ctr-manual-001 --group-id ctr-manual-001-scorers --batch-size 64 --batch-wait-ms 5 --scoring-mode vectorized --ready-file artifacts/manual-stream/worker.ready.json --stop-file artifacts/manual-stream/worker.stop
```

The marker is written after Kafka partition assignment. Workers load/warm once, process one bounded batch at a time, and use the same model/feature code as offline inference. More independent worker processes in the **same scorer group** share partitions; different groups receive independent copies. `--scoring-mode per_record` keeps Kafka batching/commit boundaries while scoring eligible rows individually for the attribution control. It does not reload the model per row.

Optionally start durable collection in another terminal, using a different group:

```shell
uv run --no-sync ctr-platform collect --topic-prefix ctr-manual-001 --group-id ctr-manual-001-sqlite --database artifacts/manual-stream/results.sqlite --ready-file artifacts/manual-stream/collector.ready.json --stop-file artifacts/manual-stream/collector.stop
```

Then run a short source/observation check in another terminal:

```shell
uv run --no-sync ctr-platform replay --data data/criteo-pilot/records.jsonl --bundle artifacts/criteo-model --topic-prefix ctr-manual-001 --output artifacts/manual-stream/replay-001 --rate 500 --warmup-seconds 3 --measure-seconds 10 --drain-seconds 5 --ttl-ms 250
```

`replay` waits for its own in-memory result collector before emitting. It does not start workers, provision topics, or write the optional SQLite database. Repeated source rows get new occurrence IDs; labels never enter scoring jobs. The requested rate and phase durations are settings, not achieved measurements.

To stop gracefully, create the worker's stop marker, let durable collection catch up if enabled, then create the collector's marker. PowerShell example:

```powershell
New-Item -ItemType File -Path artifacts/manual-stream/worker.stop
New-Item -ItemType File -Path artifacts/manual-stream/collector.stop
```

Stop markers take effect between batches. `--max-records` is also available for workers/collectors, but waits for that many assigned deliveries; it cannot manufacture missing records. A collector's returned delivery count includes already-stored replays, not just new rows or unique predictions.

## 3. Supervised experiments and repeated studies

For automatic worker startup, resource monitoring and shutdown, use `experiment` instead of the manual worker/replay sequence:

```shell
uv run --no-sync ctr-platform experiment --data data/criteo-pilot/records.jsonl --bundle artifacts/criteo-model --output artifacts/kafka-experiment-001 --workers 2 --batch-size 64 --scoring-mode vectorized --rate 500 --warmup-seconds 3 --measure-seconds 10 --drain-seconds 5 --ttl-ms 250
```

It creates a fresh namespace, starts Python worker processes with native thread limits, waits for readiness and a stable complete group, then runs the source/collector. It records worker logs, actual scoring PIDs, affinity, CPU/RSS and committed per-partition lag. On Windows, a virtual-environment launcher can be only a redirector: the harness verifies the actual scoring process belongs to its launched tree before pinning/monitoring it.

Optional `--worker-cpu-ids` and `--source-cpu-ids` accept comma-separated **logical** IDs already available to the launching process. Every worker shares the same worker mask; it is not a new allocation per worker. The harness refuses unavailable IDs and restores parent affinity. It does not silently widen host permissions or certify physical-core/SMT topology.

For a fresh repeated study and its plots:

```shell
uv --system-certs sync --locked --group dev --group research
uv run --no-sync ctr-platform study --config configs/kafka-repeated-study.json --output artifacts/kafka-study-new
uv run --no-sync ctr-platform analyze --study artifacts/kafka-study-new --output artifacts/kafka-study-new-analysis --plots
```

The [repeated-study configuration](../configs/kafka-repeated-study.json) contains machine-specific CPU masks and the local `artifacts/criteo-pilot-v2` bundle path. Adapt a **copy** for a new machine/model, and freeze it before running. Do not edit the retained plan of an interrupted study or reuse an output directory: the CLI refuses overwrites and has no generic resume flag. Continuing an interrupted schedule must preserve the existing plan/results rather than treating a new invocation as a resume.

The study controller stores a block-randomized schedule, retains failures, and continues later cases. With `cleanup_topics_after_run: true`, it deletes only each finished experiment's exact three-topic namespace after its processes/logs close; raw artifacts remain. Standalone experiments/replay do not delete their topics. Cleanup failures make that study run invalid. The [soak configuration](../configs/kafka-soak-study.json) is the separately evaluated workload; inspect its [actual results and limitations](results/KAFKA_STUDY.md#7-ten-minute-workload) before citing performance.

## 4. Outcomes and delivery guarantees

The [wire contract](specs/008-kafka-wire-contract.md) pins schema version, run/event/model identity, original emission/TTL and feature values.

| Disposition | Meaning |
|---|---|
| `scored` | A finite CTR result; collector observation still decides whether it was timely. |
| `expired` | Already expired at the batch eligibility check; no prediction for this attempt. |
| `invalid` | Trusted job identity but incompatible model features; not a prediction. |
| DLQ | Malformed/untrusted envelope, wrong requested bundle or tombstone; source coordinates, hash and bounded payload prefix are retained without inventing an identity. |

Workers disable automatic offset storage/commit. Every result/DLQ delivery callback must succeed before the synchronous input offset commit. A crash after publication but before commit replays work and can create duplicate result records. Numeric offset gaps are allowed; incomplete earlier delivered work is never skipped.

The optional [SQLite collector](specs/014-durable-kafka-collector.md) uses WAL/FULL synchronization and commits each delivery to SQL **before** committing Kafka output offsets. The unique key is the output topic/partition/offset. Collector replay of the same delivery is idempotent; a worker replay producing a new output coordinate remains a distinct audit attempt, reconciled to one logical event/model result. First observation times survive SQL replay, and later expiry cannot erase an already-observed success. Conflicting probabilities fail reconciliation.

This is **at-least-once processing with idempotent materialization**, not an atomic Kafka/SQLite transaction or platform-wide exactly-once guarantee. Malformed output or SQL failure stops the collector rather than committing past it. RF=1 process-recovery tests do not establish broker-disk, host or AZ resilience.

## 5. Evidence boundaries

- The benchmark endpoint is a **unique scored Kafka output observed by its collector**. Input acknowledgement, native scoring completion, synchronous HTTP response and durable SQLite commit are different endpoints. SQLite collection is not part of the reported Kafka-output goodput path.
- Source and benchmark collector share a monotonic clock. Workers preserve original epoch deadlines; multi-host use additionally needs measured clock skew. A late score remains late. Warm-up and drain do not become measured-window goodput.
- `claim_valid` is an integrity/control check, **not** automatic SLO attainment. Inspect scheduled versus sent counts, missing/unknown acknowledgements, deadline success, quantiles, duplicates, lag/memory and monitoring completeness. Analysis keeps invalid and incomplete scheduled cases visible.
- The bounded source/collector harness temporarily suspends automatic cyclic GC during its timed retained-audit context, records the policy, and restores the prior state. Reference counting continues; worker GC is not disabled. This is [load-generator policy](specs/019-bounded-source-gc-policy.md), not a production inference optimization. Audit memory is O(number of intended events), with an explicit record bound.
- `scoring_ns` is combined transformation/inference/output-array conversion duration for a scoring group. Its `batch_size` is the inference-group denominator, not necessarily the configured Kafka consume maximum. Do not sum a shared vector-batch duration over every row or describe it as native-only inference time.

See the [benchmark protocol](BENCHMARK_PROTOCOL.md) and [research plan](RESEARCH_PLAN.md) for experimental controls and interpretation. No final capacity estimate, HTTP requests-per-second claim, SQLite throughput result or 12% reliability improvement follows from these instructions.
