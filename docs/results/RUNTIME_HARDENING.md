# Runtime hardening and execution-context qualification

These changes form a new runtime generation. They do not repair, complete or
upgrade the [interrupted study](SELECTED_MODEL_ABLATION.md).

## Verified software changes

- [Spec 050](../specs/050-observation-runtime-closure.md) separates sealed
  observation from untimed merge/reconciliation. Supervised workers and the
  resource observer close before postprocessing; explicit clocks retain the
  original measurement/drain boundaries and legacy paired-end meaning.
- Source clients have bounded owned teardown. Late callbacks/results cannot
  rescue timed ACK/outcome counts. Unreaped actors are fatal; existing fatal
  exceptions cannot become ordinary recoverable failures during cleanup.
- [Spec 051](../specs/051-stop-on-invalid-campaign.md) adds a declared integrity
  stop, not an SLO stop. The triggering journal and failed namespace remain;
  later planned cases are not replaced or silently omitted from the plan.
- [Spec 052](../specs/052-benchmark-startup-probe.md) retains application-level
  startup readiness without recurring JVM launches inside the measured broker
  quota. Native readiness/echo and fresh two-second lag gates remain mandatory.
- [Spec 054](../specs/054-runtime-placement-continuity.md) checks explicit
  startup source/worker/observer masks in resource samples. Drift and unreadable
  placement stay sticky evidence failures. There is no periodic automatic repin.

Acceptance regressions ran red before implementation. Independent review
reproduced additional fatal-boundary errors and verified their fixes. The
preceding lifecycle/placement validation passed **627 tests, including all seven
real-Kafka tests**, at
**90.68% combined line/branch coverage**. Ruff check/format passed, validated
source bytes remained unchanged during the suite, and its fresh owned broker
stopped with volume retained. This is correctness/integration evidence, not a
new throughput result. The preceding lifecycle-only checkpoint passed 611 tests.

## Broker-probe component: useful evidence, bounded conclusion

Four fresh equal-resource arms ran in the declared ON/OFF/OFF/ON order. The
original five-second Kafka JVM healthcheck was compared with no recurring check
after identical readiness. Image, two-CPU/two-GiB limit and heap were unchanged.
All 480 measured native metadata calls succeeded within the two-second budget.

| Arm | Recurring JVM probe | Mean cgroup CPU cores | Observed peak cgroup MiB | Metadata p99 ms | Context samples |
|---|---|---:|---:|---:|---:|
| 1 | ON | 0.295 | 675.9 | 2.72 | 120 |
| 2 | OFF | 0.0418 | 377.2 | 616.12 | 118 |
| 3 | OFF | 0.0412 | 471.1 | 2.89 | 120 |
| 4 | ON | 0.314 | 602.9 | 2.90 | 120 |

Paired ON-minus-OFF CPU differences were +0.2528 and +0.2728 average cores;
observed peak charged-memory differences were +298.77 and +131.83 MiB. These are
whole cgroup observations, not isolated healthcheck RSS. OFF arm 2 retained two
skipped context samples, successful 759/1,044 ms request outliers and a 2.10-second
Docker observation. Host activity varied. The shell wrapper returned one despite
finalized arm evidence; the actual Python exit code was not separately captured.
That execution note is retained, not retried or rewritten as a clean exit.

The evidence supports removing avoidable recurring quota work. It does **not**
identify every old stall, eliminate transient delays, demonstrate model serving
throughput or qualify four-hour stability. Local archive:
`artifacts/broker-health-component-v1/`; its plan, runner, results, overhead,
clock-domain distinctions and execution note are preserved.

## Observed execution-context blocker

The new operator's first preflight stopped before native-study/model launch:
its observer inherited `[0,1]` instead of the declared source allowance. The
owned broker was stopped and volume retained. The failed preflight is preserved
at local archive `artifacts/runtime-isolation-pilot-v1.operator/`.

Further short owned-process observations found an already verified eight-CPU
mask later become `[0,1]` without repinning. An independently recorded parent and
source-child probe showed the same behavior. An approved diagnostic outside the
default managed call also observed the reset. The actor and mechanism are
**unidentified**. This does not prove that historical runs had the same drift,
but startup-only verification cannot establish continuing placement in the
current context. Old results retain their original recorded control contract;
they are not retroactively certified by the new guard.

No executable renaming, job escape, governor disabling, unrelated-process
affinity changes or global setting changes are provided. A context exhibiting
drift must not launch a supposedly controlled eight-CPU campaign. The editor
task API returned `No invocation context`; no successful workspace-task launch
is claimed. Watchdogs cannot guarantee survival across editor/host/job death.

## Manual pilot also failed before model launch

The manual terminal invocation on 2026-12-08 retained a second preflight failure
at local archive `artifacts/runtime-isolation-pilot-v2.operator/`. The handoff's
eight-second own-process probe passed, but that did not establish descendant or
future placement. The actual watchdog started on `[8,10,12,14]` at 20:36:37 UTC;
the same PID and creation time reported `[0,1]` at 20:36:40.615 UTC. Its allowance
later returned to the source mask without an operator repin. The violation stays
latched: a restored final mask cannot erase the earlier observation.

The native echo succeeded, but the pre-study guard refused model-study launch.
`native_result` is null. The operator stopped its exact owned broker and retained
the volume; the watchdog's exit code two remains a control-failure receipt, not
clean qualification. Original inputs and failed-generation receipts are unchanged.

Read-only host inspection found a game process running before the pilot and
an active game-booster session. [Norton documents](https://support.norton.com/sp/en/us/home/current/solutions/v138190318)
restricting background apps to one CPU core during gaming. This is a plausible
interference mechanism, **not identification of the affinity writer**. Relevant
game-booster logs did not identify the watchdog PID or its mask change. No game,
security service, policy or global setting was stopped or changed.

The prepared handoff now prints and retains bounded original operator/control
failure details before its unchanged nonzero-exit guard. Missing or malformed
receipts remain unknown, not success. Five new regressions first failed; all
**19 fake-only handoff tests** now pass, with independent review and PowerShell
AST validation. These are separate from the unchanged 627-test core checkpoint.
The exact executed handoff is archived alongside the read-only diagnosis under
`artifacts/runtime-isolation-manual-diagnosis-v1/`; it was not rewritten as though
the improved diagnostic ran originally. The frozen operator bytes are unchanged.

## Subsequent qualification and two distinct failures

After the user ended gaming activity, a separate 30-second parent/owned-child
probe retained all 31 expected samples for each actor. This is short sampled
stability, not causal identification of the earlier mask writer. A first new
startup then failed because Docker's default network address pools were full.
Only receipt-backed, endpoint-empty correctness-test networks were retired after
live ownership/stopped-state checks. Containers, volumes, experiment networks,
old files and network configuration snapshots were retained; old network IDs
cannot be recreated exactly. No pruning, forced disconnect or daemon setting
change occurred. That startup failure remains a separate failed generation.

The separately labelled **pilot-v4 qualified**: 300,000 measured requests all
sent, acknowledged and scored before their original deadlines; **27.073 ms p99**
and 100% timely success at 2,500 offered/s. All original control gates, clean
teardown and independent recount passed. This is a two-minute operating point,
not a ten-minute replication, measured capacity maximum or paired speedup.
Its local qualification receipt is retained under
`artifacts/runtime-isolation-handoff-v3/`.

The subsequent confirmation-v1 stopped during its first planned case, with no
completed result or original completion/clean-stop receipts. Inspection found
its native identities absent after last progress around 22:27:27 UTC. The exact
termination mechanism is unestablished; the chat-launched execution did not
survive the interruption. A later separate owned cleanup stopped its broker and
retained volume/logs. It does not manufacture original campaign closure.

The user's foreground-terminal **pilot-v5 failed differently**: its native study
exited one after exhausting the **8,192-record audit queue** (only 2,342,505 queued
bytes), then exceeding the unchanged ten-second writer-join bound. Capture
remained incomplete/unsealed. Later spool byte growth is consistent with writer
progress after the failure snapshot, not a valid run or proof of deadlock.
Recorded CPU masks remained valid. No completed measurement or confirmation
result is available for that generation.

The external observer also retained a 12.632-second command span, largely before
the recorded child creation, and a skipped observation slot. The subprocess
communication timeout is not a bound on preceding creation/scheduling time.
Broker stop CLI timeout remained a cleanup error; later saved inspection showed
the broker already exited 137 with `OOMKilled=false`. Neither this nor successful
surrounding Docker commands identifies the writer-stall mechanism.

The old operator obscured the native exit by parsing empty stdout first, yielding
a secondary `JSONDecodeError`. A separately versioned local operator-v3 now
checks exit status first and preserves bounded native-failure details. Seven
fake failure regressions and the 15 owned-affinity tests pass; independent review
included and fixed a deeply nested JSON counterexample. Executed operator-v2 and
all original receipts remain unchanged. No acceptance gate is relaxed.

## Fault-time diagnostics, not a serving repair

[Spec 056](../specs/056-audit-writer-stall-diagnostics.md) adds a best-effort Python
stack for the exact audit writer only after an already-fatal timeout: at most
16 frames, no locals, source lines or payloads. Snapshot/reporting failures
preserve the established fatal exception. There is no per-record instrumentation,
queue resizing, longer drain, new yield policy, profiler or I/O retry. Event-driven
tests distinguish blocked write and post-persistence accounting waits; they are
not a reproduced host stall or evidence that it has been fixed.

The new diagnostic source passed **635 tests**, all seven real-Kafka cases, with
**90.83% combined line/branch coverage**, Ruff and exact before/after source
manifest equality. Its fresh owned correctness broker stopped cleanly and the
volume was retained. Local archive: `artifacts/audit-stall-validation-v1/`.
This validates behaviour, not capacity, stall elimination or model quality.

The separately sealed [capture-only diagnostic](../specs/057-capture-only-diagnostic.md)
then wrote 450,000 frames / 207,328,500 bytes over 60 seconds, with exact role-file
sizes, no rejection/pending work and a 125-record queue peak. Startup/end masks
matched and no timeout/forced cleanup occurred. Maximum batch lateness was about
16 ms. This used cooperative pacing, no Kafka/models/native busy polling, cyclic
historical frames and deferred merge (`capture_complete=false`). It demonstrates
isolated buffered-writer feasibility only, not native arrivals, scoring throughput,
durability or a diagnosis/fix of the coupled stall. No long study followed it.

## One instrumented coupled diagnostic qualified, without reproducing the fault

[Spec 058](../specs/058-instrumented-coupled-pipeline-diagnostic.md) prospectively
froze one unchanged 120/120/15-second W4/B64 diagnostic, now using the validated
fault-time stack and operator-v3 reader. It qualified: all **300,000 measured
requests** were acknowledged and scored before deadline, **22.944 ms p99**, no
expiry/unsent/invalid outcomes. The independent recount passed with zero errors
or mismatches. The original gates and input seals remained unchanged.

All **1.8 million whole-capture audit frames** were written, with zero pending or
rejected records and a 563-record / 223,636-byte peak. This includes warm-up;
it is not the measured prediction count. Capture sealed/completed, actors closed,
operator cleanup errors were empty, and the broker stopped with volume retained.
Local preparation/result: `artifacts/writer-stack-diagnostic-preparation-v1/`;
native generation: `artifacts/writer-stack-pipeline-diagnostic-v1/`.

The writer timeout did not recur and therefore produced no fault snapshot. It
remains an **unresolved intermittent failure**, not a demonstrated fix. This is
one short operating point, not temporal stability, causal improvement, maximum
capacity or equivalence to the user's manual-terminal context. No retry or long
confirmation followed it; all previous negative generations remain unchanged.

## Sustained confirmation remains prospective

[Spec 053](../specs/053-runtime-isolated-confirmation.md) declares a separately
labelled pilot followed only on success by a fresh five-block confirmation.
The model, data, offered rate, TTL, drain, native threads, queue capacities,
original validity gates and balanced order remain fixed. All outputs are
exclusive new generations; no failed cell is resumed or replaced.

**Do not rerun the consumed local handoff/terminal wrappers.** Their source
manifests predate Spec 056; a future run must freeze the reviewed new source and
operator and retain new source validation. A focused diagnostic protocol must
first distinguish any next capture stall; a normal terminal alone did not establish
sustained stability. Future context checks do not replace ongoing placement gates.

No complete new confirmation or qualified optimisation gain is available. The
successful pilot is not pooled with the failed or interrupted generations. No
new Criteo fitting or held-out quality evaluation was added by this work.
