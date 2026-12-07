# Readiness-latched diagnostic: complete cohort, one failed source control

**Status: observed cohort success, still control-invalid.** All 300,000 planned
measured requests were sent, acknowledged, scored and observed within the original
250 ms deadline. Source burst fidelity still failed; this is **not** the sustained
certificate or completed paired optimisation study.

## Fixed workload and executed change

The existing [prepared/split configuration](../../configs/kafka-prepared-source-diagnostic.json)
retained 2,500 planned starts/s, 120 s warm-up, 120 s measurement, 15 s drain,
four workers, 64-record batches, the original 25-tree bundle, CPU allowances and
1 MiB role-file buffers. The actual Kafka pipeline was unprofiled; matched capture
CPU probes were off. The collector now stops its native assignment readiness
query after the first nonempty assignment ([Spec 043](../specs/043-collector-readiness-latch.md)).
This preserves the previous latched readiness semantics, validation and sampling
points; it does not skip result processing or add a new rebalance policy.

The [native component and capture experiments](CAPTURE_ATTRIBUTION.md) explain the
separate, limited measurements. Comparison with an earlier single failed run on
a shared Windows host is descriptive, **not a quantified causal speedup**.

## Closed measured cohort

| Quantity | Observation |
|---|---:|
| Scheduled / sent / input ACK / scored / timely | 300,000 each |
| Unsent / expired / unresolved / duplicate scores | 0 each |
| Sent-cohort deadline success | 100% |
| Scored-result p50 / p95 / p99 | 10.43 / 40.17 / 60.52 ms |
| Timely completions observed inside the measurement window | 299,974 |
| Observed in-window timely goodput | 2,499.78/s |
| Monitoring / clock-accounting errors | 0 / 0 |

All workers exited normally and their diagnostics were valid. The independent
Node auditor matched **1,800,000 raw trace lines**, including every measured
counter, quantile and rate. Complete sent-cohort reconciliation does not override
an input-workload failure, nor prove epoch precision or authenticity independently.

Source lateness p99 was **8.46 ms**, below its 10 ms bound. All planned starts were
emitted inside the window; the 100 ms peak was 288 against an allowed 314. However,
**89 of 12,000 ten-millisecond buckets exceeded 51 starts**, with a maximum of 85.
Thus `delivery_accounting_valid=true` but `claim_valid=false` and controller
`all_evidence_valid=false`. The same denominators, gate definitions and deadline
were retained. No long study was advanced from this result.

## Remaining periodic gaps: observer association

A bounded, exact-timestamp post-hoc scan matched source-spool rows with the
resource observer's recorded intervals. The **pre-lag** interval starts at the
sample timestamp and ends when fresh Kafka lag queries begin; it includes process
statistics and small observer bookkeeping, not just a particular library call.
Its median duration was **17.58 ms**, covering only **1.8181%** of measured time.

- All **125 source gaps over 4 ms**, including all **121 over 10 ms**, intersected
  pre-lag process-stat windows.
- All **89 failing source-burst buckets** intersected those windows; reconstructed
  counts reproduce the original 85-start maximum and 89 violations exactly.
- There were no lag-query-only or neither-window gaps above 4 ms. The network
  query windows themselves covered 0.4643% of measured time.

This is strong temporal association, **not proof that one native call or the GIL
caused every gap**. The pinned Windows `num_threads()` implementation queries a
system-wide process snapshot, and the relevant [psutil implementation](https://github.com/giampaolo/psutil/blob/release-7.2.2/psutil/arch/windows/proc_info.c)
does not release the calling Python GIL around that query. Sampling source and
four worker processes therefore repeats this work five times per tick. By
contrast, the pinned [Kafka committed-offset wrapper](https://github.com/confluentinc/confluent-kafka-python/blob/v2.16.2/src/confluent_kafka/src/Consumer.c)
explicitly releases the GIL during its blocking offset request.

The largest source capture write, 22.71 ms, occurred **during warm-up**. Measured
source writes remained below 0.84 ms; do not use the warm-up tail to blame these
measured bursts on file I/O. Split capture already has different role locks/files,
so a wall-time lock span alone likewise does not prove cross-role contention.

## Next controlled intervention

Preserve the same process/CPU/RSS/thread and fresh lag observations, but test an
owned sampler process sharing the **existing source CPU allowance**. Record its
own CPU/RSS cost rather than hiding displaced monitoring work. Keep the same
deadline, pacing, source gate and workload; compare the resulting source-gap
behaviour before attributing improvement to monitoring isolation. Do not remove
the offending observations or loosen the burst limit to produce a pass.

The [computed report](latched-source-diagnostic.json) retains actual metrics,
failure status, frozen plan/runtime/model/data/code hashes, independent recount,
bounded gap-association audit and original artifact seals. Raw traces and broker
volumes remain retained locally; only owned topics were cleaned up and the owned
broker stopped. No expanded-ML fitting or held-out evaluation was repeated.
