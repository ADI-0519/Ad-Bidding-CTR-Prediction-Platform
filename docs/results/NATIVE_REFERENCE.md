# Native poll-tail pilot and 600-second reference

Closed 2026-12-07. **Both runs passed all existing evidence gates and their independent Node recount.** This is a finite sustained reference for the existing **25-tree pilot bundle**, not the selected 400-tree model, a paired optimisation speedup or maximum capacity.

Machine-readable results and all bounded evidence hashes: [native-reference.json](native-reference.json).

## Frozen controls and qualification

Controls were committed as `0925fd29c3654aa1bff8b38f5128f8b025438aec` before the pilot. Ruff check/format passed; the complete suite, including all seven real-Kafka tests, passed **541 tests in 88.62 s**, with **90.31% branch-inclusive coverage**. The 95-file validated executable/config manifest was unchanged after the reference; both wrappers' exact before/after snapshots matched and host observers stopped.

The separately declared [kafka-native-poll-tail-diagnostic.json](../../configs/kafka-native-poll-tail-diagnostic.json) qualified the [kafka-native-poll-tail-reference.json](../../configs/kafka-native-poll-tail-reference.json); no workload retry was used. Both used 2,500 offered starts/s, 120 s warm-up, 15 s bounded drain, TTL 250 ms, four vectorized workers, batch cap 64 / wait 5 ms, prepared encoding, queued capture and a spawned process resource observer. The source polling tail was explicitly 500,000 ns at 400 us nominal interarrivals, with its CPU charged to the source role. No model fitting or held-out evaluation was run by either workload.

## Closed results

| Metric | Qualified pilot | Predeclared reference |
| --- | ---: | ---: |
| Measurement seconds | 120 | 600 |
| Scheduled / sent / ACK / scored / timely | 300,000 each | 1,500,000 each |
| Unsent / enqueue / producer errors / expired / invalid / duplicates | 0 each | 0 each |
| Deadline success and workload fulfilment | 100% | 100% |
| Collector p99 latency | 60.0779 ms | 59.8112 ms |
| In-window timely completions | 299,976 | 1,499,877 |
| In-window timely goodput | 2,499.800/s | 2,499.795/s |
| Source lateness p99 / maximum | 0.2697 / 6.5140 ms | 0.3053 / 4.8072 ms |
| Peak 10 ms starts (limit 51) | 41 | 36 |
| Peak 100 ms starts (limit 314) | 254 | 251 |
| Complete resource / lag samples | 265 / 265 | 756 / 756 |
| Independent trace lines / unique IDs including warm-up | 1,800,000 / 600,000 | 5,400,000 / 1,800,000 |

All original source checks passed: exact schedule counts, zero early/out-of-window/unsent occurrences, lateness p99, and 10/100 ms bucket limits. Accounting was valid with no missing/unknown ACKs or mixed/foreign outcomes. Cohort deadline success includes bounded-drain observations; it is not substituted for the separate in-window goodput above.

Both studies completed with valid evidence, valid worker diagnostics, no monitoring/cleanup errors, every worker actually exited with return code zero, and the owned resource observer stopped cleanly without forced termination. Topics were deleted and fresh brokers stopped; their volumes and raw traces remain local.

## Capture conservation and independent audit

| Whole-capture queued audit | Pilot | Reference |
| --- | ---: | ---: |
| Accepted = written records | 1,800,000 | 5,400,000 |
| Accepted = written bytes | 835,712,068 | 2,513,133,052 |
| Peak pending records / bytes | 284 / 210,494 | 574 / 266,200 |
| Final pending / rejected / live writer | 0 / 0 / false | 0 / 0 / false |

Capture was complete and fully drained; configured queue bounds remained 8,192 records / 8 MiB, not enlarged to obtain the result. Both independent audits are embedded in the public [machine-readable report](native-reference.json); they matched every count, latency quantile and rate with zero errors or mismatches. Original artifact paths in that report identify the local archive, not public downloads. The first pilot audit invocation is also retained there: the controller omitted `/measurement/` from its trace path, producing ENOENT; only that invocation path was corrected, with no workload rerun.

The Node auditor checks exact safe-integer monotonic source/ACK/result identity/accounting. It does **not** establish epoch nanosecond equality, monitoring health, authenticity or capacity certification.

## CPU cost and actual coverage

CPU values below are cumulative-process deltas between the first and last resource samples **strictly inside** each measurement window; they are not interpolated to missing boundaries. Whole sampled-run intervals, exact timestamps, boundary gaps, coverage fractions, each worker's PID/delta and sampled RSS are preserved in the JSON. Whole-run samples also include setup, warm-up, drain and accounting/postprocessing, so they are not labelled pure measurement CPU.

| Run | Covered / intended seconds | Source process CPU s | Separate observer CPU s | All workers CPU s | Source + observer mean cores | Workers mean cores |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Pilot | 118.948451 / 120 | 155.203125 | 2.687500 | 105.109375 | 1.3274 | 0.8837 |
| Reference | 599.075945 / 600 | 784.546875 | 14.546875 | 529.765625 | 1.3339 | 0.8843 |

The source process includes source/collector/capture and the host-context thread. Its observer is a separate process, charged to the **same** source affinity allowance `[8,10,12,14]`, not an added core budget. All four workers share `[0,2,4,6]`; the allowance is not multiplied by four. Mean cores are CPU seconds / observed wall seconds, not reserved physical cores. The tail can consume most interarrival intervals and is not described as cheap occasional spinning. RSS maxima are sampled observations, not hard peaks.

## Truthful environment and model scope

Each run captured a new format-2 ledger **before** study creation and bound/froze its exact bytes through execution. Broker actual Linux-guest readouts were cpuset `0-31`, CPU max `200000 100000`, memory max `2147483648` bytes, with pinned image `apache/kafka:4.4.0@sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f`. Native host observations were Windows, 32 logical / 16 reported physical CPUs and 66,189,336,576 RAM bytes. Native CPU/memory quota and ancestor/job limits remain null / **unverified**, not unlimited. Affinity does not prove exclusive/idle CPUs; guest CPU IDs do not prove disjointness from Windows-host IDs or a summed dedicated physical-core budget.

Bundle ID: `1a01e233a28382a8aa4e49c8c23ba67aa4f1a7c96d9a41a95a414d411f4dbc55`. Existing model SHA256: `9e26f13deba2ff73d8b6cd9679f9388136c5a8d2fcdfa91c4825ca2013f1ad48`. Canonical source SHA256: `9398361a3454c19852515b5c8e605f02bf0c28eeaf026bb5cd0a70ff0a511d6e` (40,000-row replay; reference total occurrence repeat factor 45). Repetition is not new independent ML evidence. Full source-file hashes, runtime versions, exact ledger/config/summary/audit hashes and retained large-file paths are in the JSON; neither model weights nor multi-gigabyte traces are copied into this report.

Historical failed/differently controlled reports remain unchanged. This reference establishes the reported finite workload only; a separate predeclared paired study is still required for an optimisation effect, and the 400-tree model requires its own serving qualification.
