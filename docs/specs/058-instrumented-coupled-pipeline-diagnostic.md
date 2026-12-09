# Spec 058: one instrumented coupled-pipeline diagnostic

Status: executed once after prospective freeze at commit `9a13824` and independent
plan review. The protocol below was fixed before execution; results follow it.

## Question

Does the previously observed audit-writer timeout recur in the coupled native
Kafka/scoring pipeline, and if so, where is its owned writer's Python stack at
the fatal boundary? The isolated cooperative writer test did not answer this.
Spec 056's new fault-only stack and the separately versioned operator-v3 failure
reader provide new diagnostic evidence; neither is a claimed stall repair.

## Single fixed attempt

Reuse `configs/kafka-runtime-isolation-pilot.json` without modification:

- Frozen selected 400-tree calibrated bundle and original 40,000-row replay.
  No fitting, recalibration, held-out inspection or substitute data.
- W4, B64, vectorized inference, one native inference thread per worker.
- 2,500 offered starts/s, 120 s warm-up, 120 s measurement, 15 s original drain,
  250 ms original TTL and 500,000 ns native polling tail.
- Original queued capture limits: 8 MiB payload, 8,192 records and 1 MiB stream
  buffers. No queue enlargement, extra scheduling yield or I/O retry.
- Source/observers share `[8,10,12,14]`; workers share `[0,2,4,6]`. Preserve all
  original arrival, delivery, lag, capture, placement and accounting gates. These
  allowances are nonexclusive, not independently verified OS CPU quotas.

Use new output `artifacts/writer-stack-pipeline-diagnostic-v1` and its exclusive
sibling operator generation. Preparation stays separately under
`artifacts/writer-stack-diagnostic-preparation-v1`; do not pre-create native output.
Freeze source validation, operator/wrapper, this protocol, config/model/source
identities and invocation before execution. Require the source generation that
passed 635 tests, including all seven real-Kafka tests, with exact byte equality.

The supervisor uses the existing public native-study API exactly once, fresh
owned broker/volume and unchanged benchmark startup overlay. Its declared maximum
is 900 seconds including preparation/closure; OS creation/scheduling and forced
cleanup latency are not hard-real-time guaranteed. No reparenting, breakaway,
renaming, new service or global configuration changes. A detached watchdog is
not a guarantee of survival across chat/editor/host/job interruption.

Reclaim at most the exact empty stopped correctness-test network proven by
`artifacts/audit-stall-validation-v1/result.json` if the address pool is exhausted.
Record its configuration first; require matching labels/IDs, no active endpoints
and only stopped same-project references immediately before ordinary non-force
removal. Preserve all containers, volumes, other networks and historical files.
Historical network IDs are not exactly recreatable; do not restart those test
containers. No prune, disconnect, daemon setting change or experiment cleanup.

## Interpretation and stopping

No automatic retry, replacement cell or four-hour confirmation follows. Keep
the result even if the stall does not recur or another gate fails. The diagnostic
is not a completed paired comparison or a causal improvement estimate.

On timeout, preserve native exit/error, bounded writer stack if available,
capture metadata and resource/observer timing. A Python frame is a best-effort
non-atomic observation, not a native I/O stack, antivirus attribution or deadlock
proof. A missing snapshot stays missing; never upgrade incomplete capture from
later byte growth. Retain the old v5 failure unchanged.

After all timed actors close, verify owned broker stop and retained volume,
input seals and original accounting. Run the existing independent recount only
for an actually closed, auditable trace. Report 99% timely / 250 ms p99 SLO
separately from evidence integrity. A valid short operating point does not prove
four-hour stability, maximum capacity, source-context equivalence or a fix of
the user's manual-terminal stall. No large raw scans or competing tests/profile
jobs while the diagnostic is active.

## Recorded outcome

The single diagnostic qualified: **300,000 measured requests** were all sent,
acknowledged and scored before their original deadlines; collector p99 was
**22.944 ms**. There were no expiries, unsent/enqueue failures or invalid outcomes.
The measurement window contained 299,974 timely completions (2,499.783/s);
the remaining timely results were observed within their original budgets after
the window boundary. This is not a maximum-capacity estimate.

All original arrival/delivery/lag/worker/placement/capture gates passed, as did
the independent recount with zero mismatches/errors. Queued capture accepted
and wrote **1,800,000 audit frames**, including warm-up, measurement and drain;
these are not 1.8 million measured predictions. Pending/rejected records closed
at zero, with a 563-record / 223,636-byte peak. Capture was sealed and complete.

The native study and operator closed successfully, cleanup errors were empty,
and the fresh broker stopped (exit 143, `OOMKilled=false`) with its volume retained.
Preparation/input seals remained unchanged. These later post-close checks used
the same existing receipt-qualification rules, not adjusted thresholds.

The v5 writer timeout did **not** recur. Its fault-only stack was consequently
not captured; no healthy stack is invented as a substitute. This result neither
identifies nor fixes the user's earlier coupled stall and is not a sustained
confirmation, paired gain or proof of equivalence between launch contexts.
No retry or four-hour campaign followed. The [bounded result JSON](../results/writer-stack-pipeline-diagnostic.json)
contains machine-readable counts and identities, without raw traces or ID arrays.
The full plan, outcomes, qualification, analysis and raw evidence remain in the
separately named local generations. The exact prospective Git bytes were later
archived locally as `frozen-protocol.md`, matching the original execution seal;
this public document's status/result additions were made only after closure.
