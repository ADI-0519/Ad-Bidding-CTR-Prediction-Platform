# Shared versus split audit writers

One predeclared randomized pair, with split first then shared, used the
[same profile](../../configs/kafka-audit-writer-study.json): 120 s warm-up,
120 s measurement, 15 s drain, 2,500/s, four workers, unchanged model/CPU masks
and 250 ms deadline. Both arms used the same serializer and probes. Only the
mapping of role locks/files differed. Source fingerprint was unchanged within
and across both runs: `c49959bc1d35749a4c13180b3eee253d29043a28dfa9b2147faffbc7792d0c69`.

| Measured result | Shared | Split |
|---|---:|---:|
| Intended / sent / ACKed / scored / timely | 300,000 each | 300,000 each |
| Scored-result p99 | 61.8235 ms | 64.3594 ms |
| Source lateness p99 | **13.1189 ms** | **11.3461 ms** |
| Maximum starts / 10 ms (limit 51) | **210** | **90** |
| Maximum starts / 100 ms (limit 314) | **439** | 294 |
| Accepted-job reconciliation | Pass | Pass |
| Arrival fidelity / overall control validity | **Fail / fail** | **Fail / fail** |

Both service cohorts met the deadline outcome SLO, with zero measured expiry,
duplicate, unknown ACK or unresolved ACK. Worker diagnostic gates passed; no
monitor errors occurred. Independent Node recounts matched both traces. See
[machine-readable evidence](audit-writer-comparison.json).

**Conclusion:** splitting cross-role audit locking did not produce a faithful
constant-rate source. This one pair supplies neither an independent-run confidence
interval nor a general speedup estimate. Do not certify capacity from its average
rate or select the numerically better source percentile as a confirmed effect.

## Where the new probes help

The per-role I/O summaries cover the **whole capture**, including warm-up and
drain. In particular, the split arm's largest 75.8666 ms source write was during
warm-up; it must not be reported as a measured-phase stall.

Two retained measured split examples directly align with source gaps:

| Gap starts after measurement begins | Source gap | Contained write-call wall span | Fraction of gap |
|---|---:|---:|---:|
| 15.2179677 s | 20.5273 ms | 19.3168 ms | 94.10% |
| 27.0573680 s | 22.0969 ms | 21.9626 ms | 99.39% |

Shared-arm retained examples similarly contain 17.1578 ms of an 18.5078 ms gap,
and 15.7048 ms of an 18.4295 ms gap. These are examples among the whole-capture
top-eight writes, **not a complete measured tail census**. Wall spans include OS
scheduling/GIL effects during the call, not pure filesystem or fsync latency.
They locate critical-path occupancy without identifying a disk/OS root cause.

## Prospective next treatment

Test a bounded queued writer against the split-file layout: serialize on the
originating thread with the same helper, then admit immutable bytes to a bounded
same-process writer actor. This keeps original clocks/timestamps and removes
direct write-call occupancy from the pacing/collector threads. Capacity overflow,
write failure or incomplete drain must invalidate capture, never silently discard
audit records. A writer stuck in an OS call cannot be killed safely as a thread;
fatal cleanup aborts the experiment process instead of starting another case.

This is an explicit new hypothesis and protocol, not an assertion that queued
writes already solve all arrival jitter. Neither timer boundaries nor source/SLO
thresholds change. Raw failed runs and role spools remain preserved locally.
