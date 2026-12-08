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
reproduced additional fatal-boundary errors and verified their fixes. Final
local validation passed **627 tests, including all seven real-Kafka tests**, at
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

## Ready-to-run qualification, not a claimed result

[Spec 053](../specs/053-runtime-isolated-confirmation.md) declares a separately
labelled pilot followed only on success by a fresh five-block confirmation.
The model, data, offered rate, TTL, drain, native threads, queue capacities,
original validity gates and balanced order remain fixed. All outputs are
exclusive new generations; no failed cell is resumed or replaced.

The local prepared handoff is `artifacts/run-runtime-isolated-confirmation.ps1`.
From a normal, stable authorized PowerShell terminal at the repository root:

```powershell
powershell.exe -NoProfile -File .\artifacts\run-runtime-isolated-confirmation.ps1
```

It verifies the completed source-validation manifest, performs an eight-second
own-mask continuity preflight and restores its original mask. It then uses the
existing operator for a fresh pilot. Only full evidence, original 99%/250 ms SLO,
independent recounts, placement and cleanup receipts permit the fresh complete
confirmation. Comparator SLO misses remain outcomes, not a reason to choose
another cell. `-Stage Check` performs read-only preparation checks without a
probe, broker or model. A short preflight does not guarantee future stability;
the native and external sampled guards remain required throughout.

**No new pilot or confirmation is qualified yet.** Running the prepared command
in an actually stable execution context remains necessary. Historical sources,
models, failed inputs and raw traces are unchanged; no model training or
held-out evaluation was added.
