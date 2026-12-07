# Capture attribution: bounded component evidence

**Status: diagnostic components, not pipeline or serving capacity.** These
measurements investigate the [failed prepared/split run](PREPARED_SOURCE_DIAGNOSTIC.md).
They do not retrospectively repair it or identify a single cause of its stalls.
The [computed JSON](capture-attribution.json) retains every case, bounded matched
examples, configurations and original summary/driver hashes. No raw traces were
rescanned for this report.

## 1. Native assignment query and heartbeat

Three pairs used the pinned native client (confluent-kafka 2.16.2 / librdkafka
2.16.0), an empty manually assigned 12-partition output topic, and two paced
Python threads on logical CPUs `[8,10,12,14]`. Each five-second case planned
12,500 collector poll opportunities and 12,500 heartbeat starts. No messages,
model, result decoding or audit capture ran.

The seeded shuffle happened to put the latched case first in **all three pairs**;
that order confound is retained. Columns below are latched / repeated-query.

| Pair | Assignment queries | Collector CPU ms | Heartbeat p99 lateness ms | Heartbeat unsent |
|---|---:|---:|---:|---:|
| 1 | 1 / 12500 | 125.000 / 390.625 | 0.5075 / 0.6236 | 1 / 0 |
| 2 | 1 / 12500 | 62.500 / 359.375 | 0.5978 / 0.6133 | 0 / 0 |
| 3 | 1 / 12500 | 234.375 / 328.125 | 0.5847 / 0.6223 | 0 / 0 |

Collector CPU was lower in these three latched observations. Heartbeat maximum
lateness stayed at or below 1.5243 ms; one first-case heartbeat slot was missed.
Neither mode reproduced the earlier seconds-long stalls. This empty-consumer
probe does not establish loaded-consumer GIL holding time or a causal pipeline
speedup. Static inspection of the pinned [Python binding](https://raw.githubusercontent.com/confluentinc/confluent-kafka-python/v2.16.2/src/confluent_kafka/src/Consumer.c)
and [native assignment request](https://raw.githubusercontent.com/confluentinc/librdkafka/v2.16.0/src/rdkafka_subscription.c)
motivated removing redundant synchronous queries; runtime attribution remains
narrower than that possible mechanism.

## 2. Capture instrumentation ON/OFF

Four balanced pairs reused one historical metadata triplet: 1,345 canonical
payload bytes, with a 1,346-byte sealed JSON file including its newline. Split
capture used 1 MiB per-stream buffers. Each case had five seconds warm-up and
twenty seconds measurement. At logical rate 2,500/s, the source writer scheduled
**5,000 physical source/ACK-labelled frames/s** and the collector writer
**2,500 result-labelled frames/s**. These are not broker ACKs or predictions.
Timed work excluded Kafka, model inference, result decoding/retention and fsync.

All eight closed captures conserved their admitted frames. Only one OFF case
was eligible for the component harness's admission-rate evidence; **all ON cases
are diagnosis-only and ineligible by design**, even when their measured arrivals
passed. Thus eight capture-valid cases do not mean eight fidelity/capacity passes.
Unsent counts below include warm-up and measurement; CPU is whole-role, not
matched-call or measurement-only CPU. Source / collector columns retain order.

| Block | Matched CPU probes | Unsent frames | Whole-role CPU ms | Closed capture valid | Rate evidence eligible |
|---|---|---:|---:|---|---|
| 1 | ON | 1 / 0 | 1234.375 / 1453.125 | yes | no |
| 1 | OFF | 2 / 0 | 1125.000 / 1203.125 | yes | no |
| 2 | OFF | 0 / 0 | 1125.000 / 1171.875 | yes | yes |
| 2 | ON | 2 / 0 | 1250.000 / 1296.875 | yes | no |
| 3 | OFF | 0 / 2 | 1750.000 / 968.750 | yes | no |
| 3 | ON | 2 / 1 | 1468.750 / 1546.875 | yes | no |
| 4 | ON | 2 / 1 | 1765.625 / 1265.625 | yes | no |
| 4 | OFF | 2 / 1 | 1062.500 / 718.750 | yes | no |

Largest retained matched `AuditTrace.write` wall calls in each ON case:

| Block | Source maximum microseconds | Collector maximum microseconds |
|---|---:|---:|
| 1 | 406.7 | 487.3 |
| 2 | 353.8 | 394.9 |
| 3 | 313.3 | 433.7 |
| 4 | 312.2 | 421.9 |

The largest was **487.3 microseconds**, not a reproduction of the prior 2.77-second
ACK-format stall. This idealised independently paced capture workload omits the
loaded pipeline's callback bursts, network/client work and collector decoding.
It does not exonerate capture under those different conditions.

## 3. CPU quantization prevents micro-call attribution

The thread-CPU API advertised 100 ns resolution, but these recorded increments
aligned with **15.625 ms effective updates**. All 64 retained longest-wall examples
reported a zero CPU increment despite doing real work. In block 1 ON, the source's
124,999 matched calls summed to 15.625 ms CPU, while its whole-role counter reported
1,234.375 ms. These populations are different, and quantization can correlate
with call/pacing boundaries: summing short pairs can underassign accumulated CPU.

**Zero does not mean zero CPU consumption.** The matched sums are not an estimate
of total capture CPU cost, and wall minus those CPU deltas is not calibrated
'off-CPU time'. CPU-greater-than-wall samples are retained without clamping.
Whole-role CPU includes pacing, warm-up, capture and instrumentation; lifecycle
process CPU also includes close/merge. Neither isolates disk service, GIL waiting
or host descheduling. No such fractions or causal allocations are claimed.

The result supports the bounded diagnostic implementation and the correctness of
[the readiness latch](../specs/043-collector-readiness-latch.md), not an explanation
of every prior stall. Any full-pipeline follow-up must independently meet its
unchanged source, accounting, monitoring and SLO controls.
