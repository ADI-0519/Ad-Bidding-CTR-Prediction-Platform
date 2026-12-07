# HTTP exploratory sweep: outcome limits, not capacity certification

Executed using pinned **k6 v2.4.0**, the immutable 25-tree Criteo bundle and the
[single-candidate harness](../../scripts/http-load.js). Each point had 5 s warm-up,
20 s measurement and 1 s grace, with 256 preallocated/512 maximum VUs. One Uvicorn
application process shared two inference slots, 100 ms server timeout, native
thread limits of one and disabled access logs. API and generator used logical
masks `[0,2,4,6]` and `[8,10,12,14]`; these are not exclusive reservations.

The [machine-readable results](http-exploratory.json) retain all ten points,
intended/start/drop/completion/error counts, full-client timing, configuration,
runtime and raw summary/plan/script/fixture hashes. The source fingerprint stayed
`c49959bc1d35749a4c13180b3eee253d29043a28dfa9b2147faffbc7792d0c69` throughout.
No Kafka load ran concurrently.

| Endpoint | Intended rate | Timely / all intended | Full-client p99 | Outcome gate |
|---|---:|---:|---:|---|
| `/predict` | 100/s | 2,000 / 2,000 (100%) | 5.628 ms | Pass |
| `/predict` | 500/s | 9,978 / 10,000 (99.78%) | 5.081 ms | Pass |
| `/predict` | 1,000/s | 19,815 / 20,000 (99.075%) | 20.099 ms | Pass |
| `/predict` | 2,000/s | 15,425 / 40,000 (38.5625%) | 100.780 ms | Fail |
| `/predict` | 2,500/s | 15,386 / 50,000 (30.772%) | 100.805 ms | Fail |
| `/bid` | 100/s | 2,000 / 2,000 (100%) | 5.885 ms | Pass |
| `/bid` | 500/s | 9,975 / 10,000 (99.75%) | 6.932 ms | Pass |
| `/bid` | 1,000/s | 19,775 / 20,000 (98.875%) | 15.836 ms | Fail |
| `/bid` | 2,000/s | 14,255 / 40,000 (35.6375%) | 101.365 ms | Fail + source audit failure |
| `/bid` | 2,500/s | 14,886 / 50,000 (29.772%) | 100.989 ms | Fail |

Outcome pass means ≥99% useful timely responses over **all intended slots** and
full-client p99 ≤100 ms, with completed accounting. Every response checks its
own identity, bundle, count and offline probability; bids also check exact policy
output. Latencies include failed completed attempts. Missing/dropped work has no
invented zero latency. Cohort rates include bounded-grace responses and are not
labelled pure in-window goodput.

## Failure and source evidence

At `/predict` 2,000/s there were 13,384 HTTP 503s and 11,184 transport failures;
at 2,500/s, 12,894 HTTP 503s and 21,718 transport failures. These remain failures
in the denominator, not useful throughput. `/bid` similarly failed under higher
load. The data do not isolate an inference, event-loop, networking or generator
CPU bottleneck; increasing worker counts is a future tested treatment.

The `/bid` 2,000/s point started 39,999 of 40,000 intended requests while k6
reported zero dropped iterations. The remaining slot is explicitly unaccounted;
its audit fails. Zero `dropped_iterations` alone is insufficient. All other points
reconciled intended = started + dropped and every started request finished.

A preceding two-second smoke found an actual k6 boundary extra invocation:
11 starts for 10 intended slots. That failed smoke is retained, not repaired.
The revised harness checks the actual half-open scenario window and defensive
local occurrence cap before POST, reports suppressed invocations, and adds exact
native start/completion thresholds. In the new bid smoke it visibly suppressed
one late invocation while sending exactly ten valid requests. The denominator
was neither inflated nor clamped. See [protocol](../HTTP_BENCHMARK.md).

## Limits and next use

This is **one ascending exploratory sweep per endpoint**, not randomized repeated
or sustained evidence. Per-process CPU/RSS time series were not collected for
this sweep, and fine-grained arrival pacing is not certified. Therefore these
short outcome-compliant points do not establish stable memory, generator headroom,
maximum capacity or production service reliability. Confirmation needs those
controls and independent repetitions. The existing 2,000/s HTTP goodput objective
has **not** been met or lowered.

Kafka has a different completion boundary and 250 ms deadline. Its observations
cannot be substituted for HTTP results or used as a clean relative speedup.
No real exchange, revenue, population-CTR or 12% improvement claim follows.
