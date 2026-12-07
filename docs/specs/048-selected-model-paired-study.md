# Spec 048: selected-model qualification and prospective paired study

Status: protocol specified before any selected-model qualification or formal
results. The public launcher is implemented and control-tested; qualification
and formal execution remain prospective. Earlier reference executions remain
unchanged. Implementation follows the closed-reference transition within the
already authorised project scope, not an extra permission requirement.

## Frozen model and serving policy

Use the already exported development bundle, stored in the ignored local cache
`artifacts/ml-expanded-v1/development/bundle`; its public identity/provenance is
recorded in [the execution evidence](../results/ml-expanded-v1/execution.json).
Do not fit again or select a model for favourable serving results:

- Bundle ID / manifest SHA256:
  `5e364e27365a19ffee10461df33066615a399369845fe62bfde42f169161681b`.
  The development completion seal anchors selection SHA256
  `f3204e539334693e4938f95b650cb2eb247318771a27a3670352decdb015b7a5`.
- Selected XGBoost: 400 rounds, depth 4, child weight 5, eta 0.1, one native
  inference thread. Other fitted parameters and artifact bytes stay unchanged.
- Runtime predictor is the existing `ModelBundle.predict(..., predictor="xgboost")`
  default used by workers: sigmoid of `0.9748222231864929 * raw_margin -
  0.02146497741341591`. This is **calibrated XGBoost**, not `xgboost_raw` or LR.
  The manifest seals the model/calibrator; deployed source seals this predictor
  policy. Do not imply the manifest contains a separate default-predictor field.
- Small-file checks confirmed the exact 39-field schema: I1–I13 numeric and
  C1–C26 categorical, signed-log1p numeric transform, 65,536 hash bins. Encoder
  bytes match the legacy encoder, SHA256
  `1013983bb2c8b36ed38d3f261c02fc586905f07c7d897bc57f65d294dc82b82e`.
  This is static encoder/schema parity, **not equal predictions or transferred
  performance**. Actual loading/inference qualification remains to be executed.

Do not train, retune, recalibrate, reopen held-out labels or choose raw/calibrated
serving because of final-test or throughput rankings. The earlier 25-tree runs
remain separate evidence; they do not qualify this larger bundle.

## Fixed system and staged execution

Freeze the code, locked runtime, source corpus/hash, exact bundle, native
[environment ledger](046-native-runner-environment-ledger.md), broker profile,
CPU masks and schedule before the applicable phase. Keep 2,500 planned starts/s,
250 ms original TTL, 15 s drain, 5 ms consumer wait, one native thread, prepared
source encoding, process observer, queued audit capture with 1 MiB buffers and
`source_poll_tail_ns=500000`. Source/observer share four logical CPUs; all workers
share another four. Do not multiply that allowance by worker count or claim
exclusive cores. Report the polling-tail CPU tradeoff.

Source replay remains the bounded 40,000-row corpus; repetition is not new
independent impressions, auctions or ML-quality evidence. Worker payloads remain
label-free. No phase changes rates, TTL, drain, gates or model after outcomes.

1. **A — exact-bundle qualification:** one W4/vectorized/B64 pilot with 120 s
   warm-up, 120 s measurement and 15 s drain. Require original source, accounting,
   monitoring, worker and provenance controls **and** the declared ≥99% timely /
   ≤250 ms scored-p99 SLO. On failure retain it and stop; no retries to seek a pass.
2. **B — bounded feasibility, before the long study:** each visited candidate gets
   one 120 s warm-up / 20 s measurement / 15 s drain pilot, at the same rate and
   gates. Check B64/scalar/W1 and B64/vectorized/W1; reuse A's longer, identical
   W4/vectorized/B64 control qualification rather than rerunning it for 20 s.
   A/B observations are qualification support, not pooled formal effects. Separately
   visit scalar/W1 transport sizes **B1 → B8 → B16**, stopping at the first with
   complete source/accounting/monitoring/worker/provenance evidence. **SLO results
   or favourable effect sizes do not select this transport baseline.** Preserve
   every failure and mark later unneeded ladder entries as not run. Freeze T
   before formal execution; do not restart the ladder after formal outcomes.
   B1's per-item
   acknowledgement/commit round trips may leave unresolved accepted work; do not
   waive the gate, extend drain, treat it as expired or change the offered rate.
3. **C — formal blocks:** proceed only if the fixed B64 cases have attainable
   measurement controls. Comparator SLO failure is an outcome, not exclusion. If
   no ladder entry is eligible, stop the transport contrast explicitly and use
   only the three fixed cases for the original vector/parallel contrasts. If a
   fixed case has invalid measurement evidence, do not start formal blocks under
   this draft: publish feasibility failures and separately declare any narrower
   next study. No substitute model, rate or added batch size.

## Cases, contrasts and order

Let T be the first control-eligible transport size from the fixed ladder.

| Case | Consume cap | Scoring | Workers |
|---|---:|---|---:|
| transport-scalar-w1, if eligible | T ∈ {1,8,16} | per record | 1 |
| b64-scalar-w1 | 64 | per record | 1 |
| b64-vector-w1 | 64 | vectorized | 1 |
| b64-vector-w4 | 64 | vectorized | 4 |

Predeclare these **adjacent** treatment-minus-comparator contrasts:

1. `transport_batching`: b64-scalar-w1 minus transport-scalar-w1, if estimable.
2. `vectorization`: b64-vector-w1 minus b64-scalar-w1.
3. `parallel_workers`: b64-vector-w4 minus b64-vector-w1.

Transport batching includes acknowledgement/commit amortization, not only fetch
size. A selected B8 baseline supports B8-versus-64, **not B1-versus-64**, claims.
Consume caps are not promised realized scoring batches; retain observed batch
support and its record-weighted versus batch-weighted population label.

Use five complete randomized blocks, each case once per block, with 120 s
warm-up / 600 s measurement / 15 s drain per case. Freeze seed/order before formal
execution, chosen only for order balance: each case occupies each position once
or twice and each case-pair precedes the other in two or three blocks. Record
the realized schedule and balance check; replication balance alone is not order
balance. No seed selection using measured performance. Four cases mean 20 runs,
4 h 05 min nominal phase time; three mean 15 runs, 3 h 03 min 45 s. Startup,
qualification, feasibility and close/cleanup add time. No selective reruns.

Before performance results, the first seed in `[20261207,20271207)` meeting those
balance conditions was frozen: **20261665** for the four cases in table order,
or **20261211** for the three fixed cases in table order. These came from order
checks only, not performance selection. Verify and retain the actual final plan;
changing case order requires rechecking balance, not assuming the seed suffices.

## Analysis contract before formal execution

Add an optional explicit `contrasts` list to the study plan: 1–32 objects with
exactly `contrast_id`, `baseline_case` and `treatment_case`. IDs are safe/bounded;
endpoints name known distinct cases; contrast IDs and directed endpoint pairs are unique.
Reject a simultaneous non-null top-level `baseline_case` as ambiguous. One shared
pure resolver returns the named endpoint mapping, used by configuration and
analysis before creating output. Present-but-empty/null or malformed declarations
cannot silently fall back. Omission preserves historical single-baseline
analysis. One baseline against all cases cannot isolate the three adjacent
effects above.

Reuse existing pairing/identity/runtime/environment/control checks and one metric
loop/statistics implementation. Preserve legacy goodput output keys. Each metric
must separately report planned pairs, available finite pairs, valid pairs,
missing repeats, raw paired differences and their units:

- **Primary:** paired difference in aggregate worker-process average CPU cores,
  from each run's actual first/last valid in-window resource-sample interval.
  Retain interval lengths and source/observer costs separately. This is not CPU
  per request, pure model cost or equal-service efficiency when outcomes differ.
- **Secondary:** paired per-run scored-result p99 differences, with scored,
  expired, late and unresolved support visible. All-expired/missing-p99 cases
  remain missing for this metric, never zero or infinity. Do not pool quantiles.
- Retain goodput, deadline fulfilment and source/monitoring gates. At fixed
  offered load, goodput is ceiling-limited; identical goodput is legitimate and
  does not establish spare capacity or maximum throughput.

Missing CPU does not erase available goodput; missing p99 does not erase CPU.
CPU support requires two distinct sample timestamps with positive elapsed time,
unique exact worker PID sets matching verified experiment identities, and
nondecreasing cumulative counters for **each PID**, not merely their sum. Missing
historical identities are not inferred. Source/observer CPU is excluded from
this worker-only metric and remains separately visible.
Retain invalid finite observations descriptively, never a favourable valid-only
subset. Incomplete controls cannot become a qualified comparative effect. Do not
filter out SLO failures: lower CPU while doing less useful work is not an
efficiency win. Root status/provenance failures remain failures.

The experimental units are five blocks, not millions of requests. Report paired
means and conditional Student-t intervals, stating their assumptions and small-n
limitations; per-contrast 95% intervals are not joint 95% evidence across three
contrasts, and do not license a familywise superiority claim. Five pairs do not
guarantee adequate precision or independent host conditions. This run-level
uncertainty rationale follows [Kalibera and Jones, *Rigorous Benchmarking in
Reasonable Time*](https://kar.kent.ac.uk/33611/), not a claim that their method
certifies this chosen repetition count. Keep null/mixed effects and all failures.

## Reproduction prerequisite

Before formal execution, provide a concise public native-runner guide and small
reusable launch path: capture actual format-2 broker/host evidence, establish the
initial eight-CPU source/worker union, then invoke the existing study CLI with
the frozen plan. Record native quota/memory/ancestor-job limits as unverified;
never fabricate runner cgroups. Current ignored one-off wrappers are retained
execution provenance, not a sufficient public reproduction interface. Do not
clone another hardcoded wrapper per run. The [native guide](../NATIVE_STUDY.md)
and [launcher](../../ctr_platform/native_study.py) now provide that bounded path,
with focused control/cleanup tests, not a new performance result or architecture.

### Bounded public launcher contract

`native_study.launch_native_study(config_path, broker_capture_path, output_dir)`
returns the existing study status. Its module CLI has those three arguments.
The broker capture contains already observed endpoint/image/resolved Compose
and actual broker cgroup readouts; it is not a Docker start/stop instruction.
The helper preserves that input and derives only the native runner portion from
the existing `_runtime` and declared masks. Reject an already populated runner
or a prebound configuration environment rather than silently replacing it.

Reuse `_configuration`, `_cpu_mask` and the ledger validators; require explicit
source/worker masks inside the launcher's original allowance. Validate before
creating output or changing affinity. Then create an exclusive environment
ledger, effective configuration and start-context record; set/verify the owning
process's initial source/worker union and call `run_study` exactly once. Use an
`output/study` child for the existing harness. Finally restore/verify the original
mask and preserve a completion/failure record without masking a primary exception.
Refuse every existing output generation; never overwrite input captures/configs.

Set native thread environment values to 1 before lazy project imports; this is
not proof of prior imports or exclusive hardware. The helper adds no model,
prediction, source clock, pacer, queue, topic, worker or metric implementation.
Focused tests use process/harness doubles, checking invalid/missing/outside-budget
controls fail before output/publication, immutable forwarding, overwrite refusal
and restoration on successful and failed studies. Actual execution is separate.
