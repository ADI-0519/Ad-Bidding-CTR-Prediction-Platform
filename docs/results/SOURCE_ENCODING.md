# Source encoding: bounded component comparison

**Status: source-serialization diagnostic, not Kafka or model-serving capacity.**
This compares ordinary per-record job construction with prepared immutable
feature bytes under [Spec 042](../specs/042-prepared-replay-job-features.md).
It does not resolve the independently observed clock violations or certify
source-start fidelity. No Kafka client, inference worker, collector or load
pacer ran in this experiment.

## Fixed workload and method

The unprofiled driver used 1,000 archived Criteo rows with 39 features, Windows
CPython 3.12.7 and recorded logical-CPU affinity `[0,1]` (not an exclusive-core
reservation). Both modes constructed identical occurrence-specific identities
and synthetic epoch/deadline metadata. No model was loaded or scored.

Exact wire bytes matched for all **1,000 parity cases**. Five seeded, within-block
shuffles then paired 50,000 encodes per mode: **250,000 encodes per mode** in total.
Each timed case had 1,000 untimed warm-up encodes; cyclic GC was disabled for
both timed paths and its prior state restored afterward. Preparation was outside
the repeated-encode timers but recorded separately. The realised schedule put
prepared first in four blocks and ordinary encoding first in one.

## Observed component CPU

The primary comparison is process-CPU time for each whole 50,000-encode batch.

| Block | Ordinary CPU ms | Prepared CPU ms | Prepared / ordinary |
|---|---:|---:|---:|
| 1 | 1078.125 | 281.250 | 0.2609 |
| 2 | 1421.875 | 437.500 | 0.3077 |
| 3 | 1578.125 | 406.250 | 0.2574 |
| 4 | 1218.750 | 390.625 | 0.3205 |
| 5 | 1156.250 | 468.750 | 0.4054 |

The median paired CPU ratio was **0.3077**: prepared encoding used approximately
30.8% of the ordinary path's recorded batch CPU, a **69.2% median paired reduction
for this component**. These are five batch pairs, not hundreds of thousands of
independent performance observations. Windows CPU accounting is coarse; do not
interpret the normalized figures as nanosecond-resolution call timings.

Preparing the 1,000 rows took **20.24 ms wall time** and recorded **15.625 ms process
CPU**. The canonical feature cache occupied **553,924 bytes**; this is not total
Python memory/RSS and no allocation-reduction measurement was made. Every paired
50,000-encode batch produced **36,235,090 bytes** in either mode. Equal batch byte
totals complement, but do not replace, the separate exact-byte parity checks.

## Limits and next gate

The [machine-readable result](source-encoding.json) copies the complete archived
plan/observations and records input, executed-driver and wire-source hashes,
recomputed ratios, all wall/CPU observations and preparation cost. No raw data
rows are published. The exact executed driver is retained locally under its hash;
a parameterized public reproduction driver is **not included** in this result.

This supports the narrow source-encoding intervention, not a claim that repeated
validation uniquely caused the earlier failures. It does not measure collector
GIL contention, Kafka throughput, model inference, end-to-end latency or predictive
quality. Scheduler/allocator behaviour and the workload's small fixed prefix
limit transfer to the full pipeline. The serving/decoding validation path remains
strict; prepared encoding is an explicitly recorded opt-in source mode with a
256 MiB aggregate cache-byte cap.

A newly declared pipeline run still needs clock-coherent timing and the unchanged
source/accounting/monitoring/SLO gates. No gate was relaxed, and no capacity or
controlled pipeline speedup follows from these encoding timings.
