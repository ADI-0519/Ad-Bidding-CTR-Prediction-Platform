# Spec 067: bounded paired HTTP comparison of fixed prefixes

Status: prospective; requires completed, sealed model-frontier development.
This is not the interrupted four-hour Kafka comparison or maximum capacity.

## Fixed treatment and workload

Compare only the predeclared primary pair `prefix100_sigmoid` and
`prefix400_sigmoid`, regardless of their new confirmation ranking. Use their
actual saved native-prefix bundles and the first 64 historical calibration-19
feature rows. Never send labels or use new confirmation features for load.

Reuse the existing checksum-verified k6 executable, immutable HTTP preparer and
`scripts/http-load.js` unchanged. Each request is one `/predict` candidate with
its own request ID and expected bundle/probability validation. Keep the existing
100 ms full-client/request deadline and 99% useful-timely denominator over all
intended starts; no retry, redirects or denominator clamping.

One offered point: 500 requests/s, 20 seconds warm-up, 60 seconds measurement,
one-second warm-up and final grace, 256 preallocated / 512 maximum VUs. Server:
one Uvicorn process, two inference/admission slots, 100 ms budget, no access log,
native thread environment one. Record exact commands, fixtures, script/binary/
bundle/source fingerprints and actual server health identity before each run.
Use the fixed loopback port 18080 and fail if it is occupied, without searching
for an alternative. Set `GOMAXPROCS=1` before creating each k6 process, so its Go
runtime does not initialize concurrency from the supervisor's two-CPU mask.

Use four complete paired blocks from the existing `build_schedule`, seed
20261211: AB, BA, BA, AB. This seed was chosen using schedule metadata only to
balance pair order, before any new quality or HTTP outcomes. All eight cells
remain planned. Fresh server and source per cell, no concurrent study/test job.

The parent verifies inherited allowance includes CPUs zero/one, then uses that
nonexclusive pair. Server is assigned/verified on CPU one before model startup;
the exact owned generator child is assigned/verified on CPU zero during warm-up,
before measured arrivals. Never expand an inherited allowance or periodically
repin. Sample actual PID/create-time identities, CPU time, RSS and masks on a
declared one-second cadence; retain gaps and closure costs. These logical CPUs
may be SMT siblings, not independent/exclusive physical cores or verified quotas.
No process escape, new service, global policy change or unrelated cleanup.

## Gates and failure handling

Freeze all eight logical cells and source configuration before the first run.
Bind actual fitted model identities and the same source-feature identity before
timing. Keep SLO misses as outcomes; do not replace a slower/failing model.
Missing/extra/unaccounted arrivals, dropped measured source iterations, unfinished
responses, changed inputs, invalid clock, failed resource/identity/placement
evidence or unclosed actors invalidate the comparison and stop further cells.
Preserve remaining unstarted cells and every raw result; no automatic retry.

HTTP 503/504 and transport/late responses remain failures in the SLO denominator,
not useful predictions. A non-503/504 semantically invalid response is additionally
a model/interface integrity failure. No absence is assigned zero latency. Keep
k6 threshold exit separately from measurement integrity and service attainment.

Each owned server/source has a bounded supervisor and identity-checked shutdown.
Record final stop/reap receipts and restoration. OS creation/scheduling, host or
chat interruption are not hard-real-time or survival-guaranteed. A missing final
receipt remains unknown, not a clean stop.

## Interpretation

Report all eight cells, each model's useful-timely fraction, full-client p50/
p95/p99, starts/drops/completions/errors, resource series and four paired
differences/ratios. Four blocks are descriptive, not independent requests or a
noninferiority/equivalence result. Link the separate held-out log-loss contrast
and encoded-cost study, but never substitute one completion boundary for another.

This is a co-located loopback open-loop experiment at one offered point with
short repeated windows. It is not a real exchange, production deployment,
sustained-hour certification, maximum throughput or proof that the intermittent
Kafka audit-writer stall is fixed.
