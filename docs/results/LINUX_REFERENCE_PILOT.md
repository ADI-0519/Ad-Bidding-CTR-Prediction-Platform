# Linux reference pilot: failed controls, retained evidence

**Status: failed pilot, not a sustained-capacity certificate.** The ten-minute
reference and five-block optimisation study were **not executed**, following
their prospective requirement for a valid pilot. This is an original 25-tree
serving-bundle experiment, not a performance evaluation of the expanded 400-tree
ML model.

## Frozen setup

The [declared pilot](../../configs/kafka-linux-pilot-study.json) used 2,500 planned
starts/s, 120 s warm-up, 120 s measurement and 15 s drain. Four vectorized workers
consumed up to 64 records with a 5 ms batch wait and the original 250 ms TTL.
All used the same four-logical-CPU allowance and one native inference thread.
The source/collector had a separate four-CPU allowance; the broker had two other
logical CPUs, a two-CPU quota and 2 GiB memory. These are Linux-guest allowances,
not exclusive physical-core reservations.

The pinned Python/uv/Kafka deployment used read-only source/data/bundles and a
native Linux output volume, not a Windows trace-write bind. Actual cgroups,
source provenance, every live readiness TID and a native Kafka round trip were
checked before the timed run. The original bundle's predictions matched exactly
on 32 fixed Windows/Linux fixture rows. Source and captured broker evidence
remained unchanged through execution. Preparation and extraction are described
in the [reference guide](../LINUX_REFERENCE.md).

## Observations are not acceptance

| Measured-cohort observation | Value |
|---|---:|
| Planned starts | 300,000 |
| Sent, acknowledged, scored and timely | 299,995 each |
| Planned but unsent | 5 |
| Sent-cohort deadline success | 100% |
| Scored-result p50 / p95 / p99 | 31.22 / 43.27 / 53.61 ms |
| Timely completions observed inside the measurement window | 299,917 |
| In-window timely goodput | 2,499.31/s |
| Missing acknowledged measured outcomes | 0 |

The independent Node auditor matched all measured counters, latency quantiles
and rates across **1,800,006 trace lines** and 600,000 warm-up/measured identities.
Its audit deliberately does **not** establish nanosecond epoch precision, clock
coherence, monitor health, authenticity or capacity. It cannot override the
following failures:

- **Source fidelity failed:** five starts were missed; the largest 10 ms bucket
  contained 140 starts against an allowed 51, and the largest 100 ms bucket had
  340 against 314. Source lateness p99 was 8.60 ms, within its 10 ms bound, but
  passing one check does not pass the whole policy.
- **Clock accounting failed:** two warm-up collector observations preceded their
  worker completion timestamps. Delivery accounting was therefore false even
  though the measured sent cohort was complete.
- **Worker execution failed:** worker exits were `[1, 1, 0, 2]`. One rejected a
  completion/receipt timestamp-order violation; two reported Kafka
  `ILLEGAL_GENERATION` commit failures. Three diagnostic streams contained a
  failed/uncommitted batch. All are retained; the run is not silently reclassified
  as a one-worker baseline.
- **The controller failed the scheduled run:** there was one failed case, zero
  incomplete cases and `all_evidence_valid=false`. All 268 lag samples completed
  without observer errors; healthy monitoring does not cancel worker failures.

## Exact-integer clock diagnosis

A separate post-hoc scan recovered decimal nanosecond tokens into `BigInt`, not
rounded JavaScript epoch numbers. Within each source/collector stream it found
**four source and five collector backward epoch readings**, with **zero backward
monotonic readings**. Eight large epoch-minus-monotonic offset drops were
corroborated by direct backward epoch readings; four occurred during warm-up and
four during measurement, approximately 30 seconds apart.

One collector pair advanced 280,287 monotonic ns while epoch time decreased by
1,602,131 ns. Its epoch-minus-monotonic difference changed by -1,882,418 ns.
The episode overlaps the failed worker's receipt-to-first-result interval.
Producer emission uses a fresh wall-clock read per request, not an old
epoch/monotonic conversion. Worker validation already rejects receipt before
emission; the subsequent result-construction failure implies completion before
that batch's receipt. All nine positions in the failed batch were later observed
as replayed, expired outputs.

Clock pairs are sequential, not simultaneous: offset changes can include read
spacing/preemption, so -1,882,418 ns is an exact **recorded difference**, not an
independently calibrated adjustment magnitude. The direct backward epoch readings
are separate positive evidence of clock-order violations. The responsible WSL,
hypervisor, host synchronization or clocksource component is **not identified**.
Python documents that [wall-clock readings can move backwards](https://docs.python.org/3.12/library/time.html#time.time),
unlike [monotonic interval clocks](https://docs.python.org/3.12/library/time.html#time.monotonic);
the [kernel timekeeping documentation](https://www.kernel.org/doc/html/latest/core-api/timekeeping.html)
distinguishes the clock domains. No clock setting, deadline or validity threshold
was changed to make this run pass.

A separate prospective diagnostic then sampled the source and worker CPU masks
in two standard-library-only processes for 120 seconds, without Kafka or model
inference. Each collected 60,000 samples: **one backward epoch sample, zero
backward monotonic samples and four bounded clock-offset interval drops** over
100 microseconds. Thus the observed clock behaviour is not confined to the
pipeline. This still does not identify the responsible system component or
explain every source-scheduling failure.

The probe's raw truncation flag has a reporting bug: overlapping anomaly
categories are added twice. Its four saved events per actor reconcile to every
individual counter and are below the 64-event cap, so no omission conclusion is
drawn from that flag. Raw output and the exact executed source are retained
unchanged; the machine-readable result records this caveat explicitly.

## Evidence and next execution gate

The [machine-readable result](linux-reference-pilot.json) retains metrics,
failed controls, controller status, exit codes, runtime/model/data/code seals,
independent recount, bounded exact clock findings and original artifact hashes.
The raw trace is 836,876,745 bytes with SHA256
`e283580b2d51d49643b2e378c4594118c9775b843ab0c3d2c0bc299919d104cd`.
Raw traces, telemetry, logs and both named volumes remain in the local execution
cache; they are not committed as a large duplicate dataset. The owned broker was
stopped without deleting volumes. An exited runner's cgroup CPU totals were
unavailable and were not replaced with zeros or another container's counters.

Next, establish a clock-coherent execution environment and diagnose source
start fidelity independently. Repeat a newly declared pilot with the unchanged
accounting/SLO controls; only a valid pilot justifies the long reference, then
all randomized scalar/vector/parallel blocks. Do not selectively repeat or pool
this failed case into a successful causal comparison. There is no maximum
capacity, OS-speedup, optimisation-speedup, HTTP or production claim here.
