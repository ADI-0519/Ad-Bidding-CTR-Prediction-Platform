# Spec 053: newly declared runtime-isolated confirmation

Status: prospective; no results for this generation are implied. The original
interrupted generation and all failed cells remain unchanged.

## Changes under test

Use the frozen selected 400-tree calibrated bundle and the identical 40,000-row
source. No fitting, recalibration, feature changes or held-out evaluation.
Use Spec 050's explicit observation/teardown boundary and Spec 051's declared
whole-campaign integrity stop. Apply the benchmark-only startup-probe overlay
from Spec 052; retain the default development profile unchanged.

The healthcheck component supports removing avoidable quota work, not a claim
that it caused every historical stall. The new generation must establish its
own complete source, delivery, monitoring, capture and service evidence.

## Fixed observations and qualification

Keep 2,500 offered starts/s, 250 ms original TTL, 15 s drain, one native inference
thread, prepared source bytes, process observer, queued capture with the original
8 MiB / 8,192-record bounds and 1 MiB stream buffers, and 500,000 ns polling tail.
Source and observers share logical CPUs `[8,10,12,14]`; all workers share
`[0,2,4,6]`. These are nonexclusive allowances, not verified native quotas.

First run the separately labelled W4/B64/vectorized pilot: 120 s warm-up and
120 s measurement. Require all original evidence gates, at least 99% timely
success, scored p99 at most 250 ms, clean bounded teardown and independent
recount. A failed pilot is retained and blocks confirmation; do not retry it
unchanged to seek a pass.

If qualification passes, create a fresh owned broker/volume and capture a new
actual environment ledger before one confirmation study. Reuse the exact four
original case definitions and original balanced seed 20261665: five blocks,
120 s warm-up / 600 s measurement / 15 s drain per case. Cap 8 remains a fixed
comparator selected in the earlier prospective ladder; do not substitute cap 16
because of a favourable new outcome. Pilot data is not pooled into confirmation.

`stop_on_invalid_evidence=true` stops the whole campaign after the first
measurement-integrity failure. Keep the triggering journal, failed namespace,
original schedule and all unexecuted slots. A control-valid SLO miss does not
stop or disappear. No replacement cells, source denominator changes, longer
drain, larger queue, retrospective gate adjustment or valid-only effect table.

## Context, persistence and interpretation

Capture fresh resolved Compose, image/container/volume identities and actual
limits. Record broker cgroup CPU/throttling, memory/events/pressure and I/O,
container healthcheck history and host aggregate context on a declared
10-second cadence in a separate owned observer. Record its source allowance,
CPU/RSS and Docker-CLI overhead separately; missing samples/counters are unknown,
not zero. Preserve broker/GC logs after observation. Native API/lag monitoring
retains its existing cadence and two-second deadline; context observations do
not replace or relax that gate.

Prefer a supervised background workspace task, with an exact-source manifest,
exclusive output generation and six-hour owned-process watchdog. If the editor
task API is unavailable, record that fact before execution and use the same
reviewed supervised command. Its watchdog is not a guarantee of survival across
editor, host or inherited-job termination; no job escape is permitted. Keep
owner identities and final completion/stop/cleanup receipts. A
missing receipt is not a clean stop. Do not terminate unrelated processes or
delete retained generations. Independent trace audits occur only after all
timed work closes; preserve original auditor bytes and every raw output.

Interpretation remains conditional on this hardware, native allowances, RF=1
broker and fixed replay. Resource usage while expiring work is not equal-service
inference efficiency. Missing scored p99 is not zero. Use block-level paired
statistics with the existing populations and all finite invalid observations
labelled descriptive; incomplete/failed campaigns cannot establish a qualified
five-block causal gain. No maximum-throughput, model-quality or revenue claim.
