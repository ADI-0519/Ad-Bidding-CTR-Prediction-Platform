# Native polling tail: timing precision has a CPU cost

**Status: idle native-pacer calibration, not serving capacity.** This tests the
opt-in [Spec 047 tail](../specs/047-native-poll-pacing-tail.md), keeping zero as the
legacy default. It does not certify the full pipeline or guarantee that a later
final-slot miss cannot occur.

## Fixed experiment

Four balanced pairs compared zero and 500,000 ns tails on Windows CPython 3.12.7,
confluent-kafka 2.16.2 and librdkafka 2.16.0. Two pairs ran the tail first and two
ran zero first. Each case scheduled 12,500 starts at 2,500/s over five seconds on
logical CPU allowance `[8,10,12,14]`, without an extra CPU grant or exclusive-core
reservation. The benchmark source remained unchanged during calibration.

The native producer was idle: **no bootstrap, messages or callbacks**, and no
model, collector, encoding or audit capture. Every case had zero missed, early
or outside-window starts and passed the component arrival checks. Zero-tail
cases also passed; this short experiment did not reproduce the loaded endpoint
failure. No queue workload or overload behavior was exercised.

## Recorded observations

Columns below are zero tail / 500 microseconds. CPU is whole-process time for
the case; recorded wall duration is approximately 5.10 s because timing starts
before the 100 ms future-origin lead-in to the five-second schedule. Windows CPU
accounting is coarse, not nanosecond-accurate per-call attribution.

| Pair | Order | Start-lateness p99 microseconds | Process CPU seconds | Native poll calls |
|---|---|---:|---:|---:|
| 1 | 500 microseconds first | 495.8 / 0.9 | 0.109375 / 5.000000 | 9,976 / 13,632,855 |
| 2 | zero first | 504.2 / 11.2 | 0.234375 / 4.906250 | 9,988 / 11,277,877 |
| 3 | zero first | 512.3 / 7.9 | 0.265625 / 4.953125 | 10,000 / 11,866,141 |
| 4 | 500 microseconds first | 504.7 / 7.7 | 0.078125 / 4.921875 | 9,992 / 10,609,589 |

The tail's observed p99 was 0.9 to 11.2 microseconds versus 495.8 to 512.3 microseconds
with zero. This precision came with **4.90625 to 5.0 CPU seconds**, versus
**0.078125 to 0.265625 seconds** for zero: approximately **one busy core** during the
active schedule. A 500 microsecond tail exceeds the 400 microsecond slot period,
so near-continuous polling is expected, not a cheap occasional final check.

## Scope and next gate

In a loaded source, polling also serves acknowledgement callbacks. The actual
intervention therefore changes **pacing and ACK-service frequency**, not only a
sleep primitive. Native polling can release the GIL around native work, while
callbacks reacquire it and execute real work; callback duration, GIL reacquisition
and OS preemption are not bounded by the tail threshold. No zero-future-miss,
cancellation-time or hard real-time guarantee follows from these observations.

The [machine-readable result](native-poll-tail.json) retains the exact plan, all
eight cases, raw-start array byte counts/hashes, recorded wall/CPU totals, poll
counts, paired tables and driver/source seals. The executed driver remains in
the local archive; a separate public calibration CLI is deferred. No raw data
or model predictions are published or required by this idle fixture.

A newly declared pipeline run still must meet every unchanged source, accounting,
monitoring and SLO gate. The source CPU cost must remain visible within the same
four-logical-CPU allowance. This result is not Kafka/model throughput, an
end-to-end speedup, or a production capacity certificate.
