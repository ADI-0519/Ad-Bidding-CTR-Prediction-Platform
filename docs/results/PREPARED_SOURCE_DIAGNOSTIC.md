# Prepared/split diagnostic: completed, but not accepted

**Status: failed controls and SLO; not capacity certification.** This is the
separately [predeclared diagnostic](../../configs/kafka-prepared-source-diagnostic.json),
not a successful continuation of an earlier failed run.

## Setup

Windows source/collector and four native workers replayed the original 40,000-row
Criteo pilot through a fresh Docker Desktop RF=1 broker. The original 25-tree
bundle, 2,500 planned starts/s, 120 s warm-up, 120 s measurement, 15 s drain and
250 ms deadline were retained. Source and workers used separate four-logical-CPU
allowances, not exclusive host reservations; the broker retained its two-CPU
quota and 2 GiB memory limit. Source encoding was explicitly `prepared`; audit
capture used the already implemented split writer with 1 MiB buffers.

The cache contained 40,000 prepared rows and 22,176,709 canonical feature bytes,
within the unchanged 256 MiB cache-byte budget. This is payload storage, not total
Python/RSS accounting. Workers still validated and scored ordinary wire requests.

The corrected [clock doctor](../CLOCK_DIAGNOSTIC.md) sampled for approximately
120 seconds: 59,947 samples, no sampled backward epoch/interval readings or
resolution-separated offset drops. Its status is `no_anomalies_observed`, **not**
clock-stability certification. The earlier probe with a coarse Windows interval
clock is retained as an instrumentation failure: it recorded no epoch reversals
but generated quantization-related offset flags. Regression tests cover the
corrected high-resolution clock selection and conservative resolution padding.

## Measured results

| Quantity | Observation |
|---|---:|
| Scheduled starts | 300,000 |
| Sent / input acknowledged | 239,707 each |
| Unsent | 60,293 |
| Scored / expired | 43,113 / 108,295 |
| Acknowledged but unresolved after the bounded drain | 88,299 |
| Timely / observed in-window timely completions | 17,758 each |
| Sent-cohort deadline success | 7.4082% |
| Observed in-window timely goodput | 147.98/s |
| Scored-result p99 | 7,919.61 ms |
| Source initiation lateness p99 | 28,349.61 ms |

Source burst limits failed: 666 starts in the largest 10 ms bucket against an
allowed 51, and 2,161 in the largest 100 ms bucket against 314. The monitor recorded
three timeouts. All four workers exited normally and worker diagnostics were
valid; no collector clock-order audit errors were recorded. Neither normal exits
nor absence of clock errors cancels failed source, delivery, monitoring or SLO
controls. The controller completed one scheduled case with `claim_valid=false`
and `all_evidence_valid=false`; process exit code zero was not a performance pass.

The independent Node auditor matched counts, rates, quantiles and the unresolved
identity set over **1,266,467 closed trace lines**. Matching a recount establishes
internal accounting consistency, not a successful workload or clock certification.
The [computed JSON](prepared-source-diagnostic.json) retains the frozen plan,
runtime/source/model hashes, failed metrics, actual worker exits, diagnostics,
preflight, fresh-broker proof and original artifact seals. Large unresolved-ID
lists and raw traces remain locally retained rather than duplicated in Git.
Only the three owned experiment topics were deleted after completion; the broker
was stopped and its volume retained.

## Interpretation and next gate

The separately measured [encoding CPU reduction](SOURCE_ENCODING.md) is genuine
for that component workload, but did **not** establish full-pipeline improvement.
This diagnostic changed encoding and capture together on a non-exclusive Windows
host. It cannot identify either treatment's isolated effect or be pooled with
earlier Windows/Linux runs as an OS-speedup comparison.

Source pacing, collector/capture costs, sustained backlog and shared-host effects
still need attribution. A further optimisation needs a reproduced bottleneck and
an isolated comparison; another claimed long-run certificate or multi-hour paired
study is not justified by this result. No deadlines, source gates or denominators
were relaxed, and no expanded-ML fitting or held-out evaluation was repeated.
