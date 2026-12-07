# Queued capture: retained negative results

Both queued-capture diagnostics failed before completing a measured workload.
Neither supplies a throughput/latency result. The [curated evidence](queued-capture-failures.json)
binds each audit/failure report to its hash and production fingerprint.

| Capture diagnostic | File buffering | Frames admitted and written | Peak pending records | Rejected frames | Capture valid |
|---|---|---:|---:|---:|---|
| v4 | Historical implicit Python buffering | 293,807 | 8,192 | 2 | No |
| v5 | Explicit 1 MiB per role | 877,412 | 8,192 | 2 | No |

The queue limits stayed **8 MiB payload / 8,192 records including in-flight**,
with a 2 MiB frame limit and 10 s drain. The v5 file buffers add a separate fixed
2 MiB allowance; the queue limit is not a total-process RSS cap. Both actors
stopped and drained every admitted frame after capture rejected further work.
All owned model workers exited normally, affinity cleanup completed and source
fingerprints were unchanged. Failed spools and broker namespaces are retained.
Kafka records remain subject to the configured one-hour retention; retained raw
local capture files, not indefinite broker storage, are the experiment archive.

**Admitted trace frames are not the same population as broker-accepted requests.**
Rejection can occur after publication, so neither failed capture proves complete
request/result accounting. Producer shutdown reported messages still queued or
in flight; these are ambiguities, not proven broker loss. Missing observations
must not be assigned zero latency or silently excluded.

In v4, peak payload was about 5.50 MB: the record limit was reached before the
byte limit. Whole-capture source write-call wall maximum was 410.2172 ms,
collector maximum 169.8295 ms, and source queue-wait maximum 804.1848 ms. These
include scheduling and GIL effects; no filesystem/GIL root cause is established.

The 1 MiB candidate completed more capture before failure, but that sequential
observation is **not a causal speedup or a successful fix**. Its retained final
source rows are still warm-up rows, including explicit unsent occurrences. A
completed measured cohort does not exist for either trial.

## Implemented safety and validation

[Spec 030](../specs/030-bounded-queued-audit.md) defines sticky overflow/write
failure, byte/record conservation, actor-owned stream close and bounded drain.
An unjoinable writer raises a process-fatal exception. Regression tests verify
that reporting errors cannot downgrade that fatal exception into an ordinary
case failure, and a study cannot start another case with a live writer.
[Spec 031](../specs/031-explicit-audit-buffering.md) makes buffer size explicit,
reports its extra memory and verifies identical fully closed raw bytes.

Shared foreground capture remains the default. Queued capture is **experimental,
not the recommended capacity profile**. Neither queue/deadline limits nor the
99% / 250 ms SLO were relaxed to obtain a pass.

## Remaining technical milestone

Profile source/capture service rates and write/handoff occupancy independently,
then evaluate process-isolated capture or an appropriate native/Linux source
profile with predeclared controls. Also use a dedicated fresh reference broker:
the reused development broker had 304 topics / 1,316 partitions when inspected
after v5, including accumulated test namespaces. This is a threat to repeatability,
not proof that broker state caused these failures. Preserve old volumes/evidence;
do not delete arbitrary namespaces to obtain a favourable run.

Only after source fidelity, complete capture, fresh monitoring and service SLO
pass together should the longer reference, randomized scaling contrast and fresh
ML evaluation proceed. The negative results are part of the research evidence,
not a reason to tune toward a prewritten percentage.
