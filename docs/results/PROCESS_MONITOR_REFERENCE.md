# Process monitoring: closed reference and queued follow-up

**Status: both runs completed, but failed source controls. Neither certifies
sustained capacity or advances a formal optimisation comparison.** The earlier
[passed 120-second pilot](PROCESS_MONITOR_PILOT.md) remains a pilot; its success
did not guarantee that the longer execution would pass.

## Frozen executions

Both separately declared runs used the original **25-tree bundle**, 40,000-row
Criteo replay, prepared source encoding, four vectorized workers consuming up to
64 records with a 5 ms wait, 2,500 planned starts/s and the unchanged 250 ms
deadline. Windows source/collector and the process observer shared the source's
four-logical-CPU allowance; all workers shared another four-CPU allowance.
These were non-exclusive allowances, not reserved physical cores.

The long reference used split capture with 1 MiB buffers, 120 s warm-up, **600 s
measurement** and 15 s drain. The queued follow-up used the bounded queued writer,
the same buffers, 120 s warm-up, **120 s measurement** and 15 s drain. Different
durations, execution times and capture placement prevent treating these two
single runs as a matched causal comparison.

Their recorded implementation checkpoint was `1cc2f6a`. Both archived pacers were
verified against their source seals: these were the legacy sleep/poll path,
**before Spec 047's poll-tail control**. Their requested metadata has no such
field; the new option is not retroactively inserted. The subsequent native
format-2 environment ledger was also not used, and the original null environment
fingerprints remain null. No new ML fitting or held-out evaluation occurred.

## Measured-cohort observations

| Quantity | Split reference, 600 s | Queued follow-up, 120 s |
|---|---:|---:|
| Scheduled starts | 1,500,000 | 300,000 |
| Sent / acknowledged | 1,499,999 each | 299,999 each |
| Unsent | 1 | 1 |
| Scored / expired | 1,499,954 / 45 | 299,999 / 0 |
| Timely scores | 1,499,855 | 299,999 |
| Late scored outcomes | 99 | 0 |
| Unresolved acknowledged / unknown acknowledgements | 0 / 0 | 0 / 0 |
| Sent-cohort deadline success | 99.9904% | 100% |
| Scored-result p99 | 65.4581 ms | 69.028 ms |
| Timely completions observed inside measurement | 1,499,832 | 299,973 |
| In-window timely goodput | 2,499.72/s | 2,499.775/s |
| Source-start lateness p99 | 0.5986 ms | 0.6958 ms |
| Whole-run complete lag samples | 763 | 267 |

Latency quantiles cover scored measured-cohort outcomes observed by bounded
drain, not expired or absent outcomes. In-window goodput excludes drain
completions and is not rounded to the offered rate. Whole-run monitoring counts
include startup/warm-up/drain; they are not continuous coverage.

Both runs had valid delivery accounting, four normal worker exits, valid worker
diagnostics, zero monitor errors and no collector clock-order audit errors.
Observer final lifecycle CPU was 20.953125 s and 8.3125 s respectively, with
separate CPU/RSS evidence retained; those are not measurement-only CPU costs.
Both controllers completed their scheduled case with `claim_valid=false` and
`all_evidence_valid=false`. Successful process exit is not acceptance.

## Why the long reference failed

The source missed one measured start. Two 10 ms buckets exceeded the limit of
51 starts, with a peak of **153**; one 100 ms bucket exceeded 314, with a peak of
**353**. Passing p99 lateness did not excuse those bursts. There was also one
unsent warm-up occurrence, retained separately from the measured denominator.

The retained source buffered-write probe recorded **59.6608 ms** from measurement
offset **+295.3581777 s to +295.4178385 s**, entirely inside measurement. Summary
maximum interarrival gap was 59.7855 ms and maximum start lateness was 59.5204 ms.
This is a candidate capture-related pause, not an independently isolated disk
cause: the write wall interval can include I/O, GIL and scheduling delays. No new
whole-trace timing-correlation scan was performed to prepare this report.

## Why the queued follow-up still failed

All measured source checks except `zero_unsent` passed: peak 10 ms / 100 ms counts
were **33 / 255**, maximum lateness was **5.8681 ms**, and all sent requests scored
on time. The one unsent request still violates the prospectively fixed gate.

The queue accepted and ultimately wrote **1,799,998 frames / 835,886,355 bytes**,
including warm-up, measurement and drain. It finished with zero pending frames
or bytes and zero rejections. Separate peaks were **388 pending frames** and
**178,266 pending bytes**, within the unchanged 8 MiB / 8,192-frame limits. These
are serialized-payload counts, not total process memory, in-window persistence
or fsync/transaction durability. Moving writes did not remove foreground
serialization or establish an isolated speedup.

A bounded last-1-MiB inspection of the closed source spool found the missing
measured occurrence was the final scheduled ID, targeting **400 microseconds
before measurement end**. Its reason is `phase_elapsed_or_collector_stopped`.
The record has **no actual rejection or wake-up timestamp**, so it cannot prove
Sleep overshoot rather than another delay. The exact bounded excerpt's size,
offset and hash are retained in the computed JSON; the large spool was not copied.

## Retained evidence and next gate

The independent Node recounts matched counters, rates, quantiles and unresolved
sets with zero errors/mismatches across **5,399,996** and **1,799,998** closed trace
lines. They establish internal recount consistency, not epoch precision,
monitor health, authenticity or capacity certification.

The [bounded computed evidence](process-monitor-reference.json) retains original
metrics, failed checks, source/model/runtime seals, controller status, queue
conservation, observer cost and small-input SHA256 seals. Raw trace sizes are
recorded; no new full raw-trace hash was computed for this report. Large traces,
telemetry and prior failures remain locally retained. The owned broker was
stopped without deleting its volume; only owned experiment topics were cleaned.

A separately declared pacing intervention must first pass its unchanged pilot
controls, with its CPU tradeoff reported, before another long reference. Neither
failed run is pooled into a favourable paired study. There is no HTTP, SQL-sink,
maximum-capacity, production, real-exchange, new-model throughput or prediction-
reliability improvement claim here.
