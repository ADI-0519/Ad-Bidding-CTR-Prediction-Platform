# Development progress

## 2026-12-10/11: independently selected budgets and matched Linux serving

Final full local validation passed **879 tests**, including all nine real-Kafka
cases, with **90.36% combined line/branch coverage** and unchanged source
manifests. The fresh correctness broker was stopped. A hosted-Windows path-alias
fixture failure was reproduced and corrected without changing serving behavior;
Windows and Linux CI then passed.

[Spec 069](specs/069-budget-specific-model-selection.md) now trains twelve fresh
400-round trajectories, evaluates all 48 configuration/budget candidates on old
tuning data and selects separately at 25/100/200/400 rounds. Actual native-prefix
equivalence to standalone low-round training is tested. The encoder and prior
selected LR coefficients are frozen; no new LR fit or duplicated inference path
was added. One-shot confirmation used **300,000 new records**, six shards labelled
3-5 March. The [full study](results/BUDGET_SELECTION_STUDY.md) retains all nine
estimators, 48 tune scores, selected configurations and structural complexity.

The calibrated 100-model had **0.565% higher held-out log loss** than the
400-model, with conditional paired difference **+0.000775976** and interval
**[+0.000665641, +0.000903193]**. In five matched component blocks, primary
100/400 CPU-ratio medians were **0.789 / 0.893** at batches one/64. These are
descriptive cost observations, not equivalent quality or a globally optimal
search. The older single-parent study used a different holdout and is not a
before/after baseline.

Exact serving identities were [publicly frozen before final-label access](results/budget-serving-protocol-freeze.json).
All 90 cost blocks, 180,000 measured calls and 5.85 million encoded row
occurrences completed. Source/model/input seals and actual interpreter closure
passed; every stage restored its original parent affinity.

[Specs 068](specs/068-bounded-http-shutdown.md) and
[070](specs/070-linux-http-reference.md) add bounded HTTP drain and a reusable
Linux operator. A deterministic diagnostic reproduces the installed Windows
Proactor cleanup defect without patching the standard library. The first Linux
preflight reached health but failed before load on ANSI-decorated Docker stats;
normal SIGTERM exit 143 was also initially misclassified. Actual sleep-only
format reproduction, regression tests and two independent reviews preceded the
separate [spec 073 repair](specs/073-linux-observer-and-exit-repair.md).

The [repaired Linux campaign](results/LINUX_BUDGET_HTTP.md) completed its pilot,
all eight paired cells and the conditional ten-minute soak. At **500/s** the
soak started/completed **300,000** requests, with **99.7063% useful-timely**,
**8.613 ms full-client p99**, zero dropped/unknown/unfinished work and verified
normal shutdown. Busy/transport/late outcomes remain counted. One CPU ceiling,
2 GiB, eight slots and a shared-host generator are not physical reservations or
maximum-capacity certification. All three agents acknowledged a no-tool/no-job
barrier before timed work; original preflight/Windows failures remain separate.

The next Linux Kafka comparison was gated by [spec 074](specs/074-linux-kafka-clock-precondition.md).
Both 120-second role probes completed 60,000 samples and reported clock
anomalies. Detailed output export also failed, so unavailable anomaly details
remain unknown. **No new Kafka load was released.** The
[clock-gate record](results/LINUX_KAFKA_CLOCK_GATE.md) distinguishes that blocked
epoch-deadline comparison from valid monotonic HTTP observations and historical
Windows Kafka checkpoints. No host clock or governor changes were made.

## 2026-12-10: fixed-parent model-size and baseline comparison

[Specs 064](specs/064-model-prefixes-and-lr.md),
[065](specs/065-sealed-model-frontier.md) and
[066](specs/066-prefix-cost-contract.md) share the existing trainer, bundle
publication, inference, evaluation and cost harness. Actual 25/100/200/400-round
native prefixes are verified against the fixed parent; all eight raw/sigmoid
bundles share one new development-selected LR baseline. The default calibration
cost contract still requires identical weights. No duplicate scorer was added.

Full-source validation passed **809 tests**, including **nine real-Kafka cases**,
with **90.66% combined line/branch coverage**, Ruff and unchanged source manifests.
The fresh validation broker was stopped, retaining its owned volume. All four
Windows/Linux GitHub push/PR checks passed on prospective commit `c7d74a0`.
Independent tests/reviews include actual native-prefix proofs, legacy coefficient
compatibility, exact artifact inventory, shared margin passes, confirmation access
claims and a reproduced/fixed loader-time manifest-rebinding race.

Source and the [fixed protocol](../configs/model-frontier-protocol.json) were
pushed before any new confirmation acquisition. Five LR fits selected **C=0.1**
using only old tuning data; four sigmoid fits used old calibration data. No
XGBoost model was retrained. The sealed once-only **300,000-record** confirmation
then covered six previously unused shards labelled 28 February and 1-2 March.
The 100-sigmoid minus 400-sigmoid primary log-loss difference was **+0.000923453**,
with conditional six-shard interval **[+0.000817845, +0.001030552]**.

All **90 encoded-cost blocks / 180,000 calls / 5.85 million row occurrences**
completed. Median paired 100/400 CPU ratios were **1.000** and **1.015** at batches
one and 64: these noisy observations do not establish a smaller-model saving.
All phase interpreters closed, original parent affinity restored and source/input
seals matched. The [report and figures](results/MODEL_SIZE_FRONTIER.md) retain all
nine estimators, cohort metrics, LR trials and primary contrasts. This studies one
historically selected trajectory, not best-at-budget models, equivalence, broad
population confidence or end-to-end capacity. A separate bounded HTTP comparison
was governed by the unchanged prospective
[spec 067](specs/067-paired-prefix-http-study.md).

The HTTP attempt closed six of eight planned cells, stopping on the sixth with
**64 dropped starts**, **93.69% useful-timely outcomes** and **121.261 ms p99**.
Its complete counter conservation is not faithful zero-drop offered load or SLO
attainment. Five earlier cells met their instrumented gates; the final server
required forced owned cleanup. All actors were closed and parent affinity
restored. Two cells remain unstarted. Concurrent metadata-only validation and
possible presentation/preparation overlaps additionally violate the isolation
plan; their exact affected cells are unknown. The
[full HTTP report](results/PREFIX_HTTP_STUDY.md) retains these deviations and all
attempted/unstarted outcomes. No completed isolated model-serving comparison,
causal model-size speedup or automatic replacement run is claimed.

## 2026-12-09: sealed recalibration study and matched inference component

[Specs 059–062](specs/059-calibration-maps.md) implement immutable numeric
raw/sigmoid/isotonic/beta maps, version-two bundles with unchanged native/linear/
encoder bytes, shared margin inference, gated later-data acquisition and exact
raw-cost observation seals. Existing version-one prediction paths remain intact.
Independent reviews reproduced overflow, artifact-inventory, hash/read binding,
export and timing-publication defects before their fixes.

Full validation passed **758 tests**, all eight real-Kafka cases, with **90.93%
combined coverage**, Ruff and exact source-manifest equality. The earlier run
failed an existing one-second fixture's all-starts assertion (19/20 sent). Its
documented test-only correction requires positive exact sent/unsent/ACK/completion
accounting and zero transport errors; no production source/SLO gate changed.
Both validation generations remain, with fresh brokers stopped and volumes kept.

The [frozen calibration protocol](../configs/calibration-study-protocol.json) and
source were pushed before acquisition. Exactly 500,000 new records were acquired
in stages: 23 fitting, 24 selection, 25–27 once-only confirmation. Six matched
100,000-row fits plus raw yielded seven candidates; historical sigmoid and frozen
LR remained descriptive comparators. Candidate/deployment seals preceded later
access. Selected pooled beta improved confirmation log loss from **0.137124023 to
0.137077912**, with conditional six-shard difference interval
**[−0.000086071, −0.000014591]**. Brier worsened slightly; recent beta and historical
sigmoid had lower confirmation loss but did not replace the preselected primary.
The full [report](results/CALIBRATION_STUDY.md) retains all outcomes and caveats.

The original combined execution remains failed because CPU eight was unavailable
at cost setup, before any timing blocks. The independent quality stages completed.
[Spec 063](specs/063-available-cpu-calibration-component.md) then declared a separate
CPU-zero component: 90 verified blocks, 180,000 measured calls, 5.85 million
encoded-row evaluations, unchanged source/models/input and restored affinity.
This is exploratory component evidence—not end-to-end latency, per-model RSS,
cost equivalence, sustained throughput or a completed model-size frontier.

## 2026-12-09: one frozen coupled diagnostic completed

[Spec 058](specs/058-instrumented-coupled-pipeline-diagnostic.md) was committed
prospectively, then executed once with the unchanged W4/B64/2,500/s pilot profile,
the 635-test-validated core and separately reviewed operator-v3. No retry or full
confirmation was chained to it. All 300,000 measured requests were timely, with
p99 **22.944 ms**; original source/control/SLO, independent recount, capture and
cleanup gates passed. Input seals remained unchanged, native actors closed, and
the fresh broker stopped with its volume retained.

Whole-capture queue conservation covered 1.8 million frames including warm-up,
not that many measured predictions. Pending/rejection ended at zero with a
563-record peak. The prior writer timeout did not recur, so no fault stack was
captured. Its cause remains unresolved; this is not a stall fix, sustained
confirmation, causal gain or maximum-capacity claim. Earlier failures and their
raw evidence remain intact. No Criteo fitting or held-out evaluation occurred.

## 2026-12-08: retain actual capture failure and fault-time writer evidence

The [runtime report](results/RUNTIME_HARDENING.md) separates a newly qualified
two-minute pilot (300,000 timely results, p99 27.073 ms), interrupted confirmation
and the user's later manual pilot-v5 failure. The latter exhausted the original
8,192-record audit limit and exceeded its ten-second writer-join budget. Masks
remained valid. The queue/stall cause is unknown; late bytes do not upgrade the
failed capture. No failed cell was resumed, hidden or pooled with successes.

[Spec 056](specs/056-audit-writer-stall-diagnostics.md) adds only fault-time,
bounded stack evidence for the exact writer, without locals, source or payloads.
It also preserves an already-established fatal timeout when diagnostic reporting
is interrupted. Event-controlled tests first reproduced missing evidence and
fatal replacement; independent review found no new blocker. Full local validation
passed **635 tests**, all seven real-Kafka cases, **90.83% combined coverage**,
Ruff and unchanged source manifests. The fresh correctness broker stopped with
its volume retained. No native serving load/profiler, Criteo fitting or held-out
evaluation ran for that correctness validation.

A separate local operator-v3 fixes the reporting bug that parsed empty stdout
before checking native exit one. Seven fake failure tests (including a reviewed
deep-JSON counterexample) and 15 affinity tests pass. Executed operator-v2 and
original receipts remain unchanged. The new diagnostics do not repair the
unidentified serving stall or make another four-hour campaign ready to run.

The single prospective [Spec 057](specs/057-capture-only-diagnostic.md) component
then closed 450,000 audit frames / 207,328,500 bytes under cooperative pacing in
60 seconds. Exact queue/file-size conservation passed, with no rejection or
pending work and a 125-record peak. This was not predictions, native replay,
constant-rate source fidelity, durability or merged-trace validation. It does
not identify or eliminate the coupled stall. No further long study was launched.

## 2026-12-08: manual preflight diagnosis and calibration-study draft

The [runtime report](results/RUNTIME_HARDENING.md) records the user's manual-terminal
pilot failure: transient watchdog affinity drift, latched before native model-study
launch. A passed eight-second parent probe did not establish future child stability.
A running game/active boosting is a supported interference candidate, not an
identified mask writer. No host policy or user process was changed or stopped;
no failed generation was retried. The frozen operator and 627-test core remain
unchanged. A local handoff diagnostic now exposes retained underlying errors;
five new regressions ran red first and all 19 fake-only handoff tests pass.

Independent primary-source and scientific review produced
[draft Spec 055](specs/055-calibration-quality-efficiency-study.md): frozen-base
calibration across unused source partitions and matched serving costs. It separates
calibration fitting, selection and once-only confirmation, includes raw/sigmoid/
isotonic/beta maps with matched window budgets, and retains uncertainty and sample
limitations. Only release metadata was inspected. No new records, labels, fits or
quality results were consumed; exact numerical/manifest/runtime settings still
need an executable freeze.

## 2026-12-08: observation closure, integrity stop and placement continuity

[Specs 050](specs/050-observation-runtime-closure.md),
[051](specs/051-stop-on-invalid-campaign.md),
[052](specs/052-benchmark-startup-probe.md) and
[054](specs/054-runtime-placement-continuity.md) harden the measurement lifecycle:
seal capture and stop supervised runtime before untimed postprocessing, exclude
late teardown admissions, bound owned client cleanup, preserve fatal exception
precedence, stop strict campaigns on integrity failure rather than SLO failure,
and retain sampled placement drift without repinning. The benchmark-only broker
profile keeps the application-level startup check but avoids recurring JVM work.

The [hardening report](results/RUNTIME_HARDENING.md) preserves the four-arm
probe-cost screen and its outlier/execution limitations. Independent source
review reproduced fatal-boundary defects before their repair. Final validation
passed **627 tests**, including all seven real-Kafka tests, with **90.68% combined
coverage**, Ruff and exact before/after input-manifest equality. Its fresh owned
broker stopped and its volume was retained. No original experiment was rewritten.

Short owned-context probes then observed declared masks changing to `[0,1]`
after verification; the actor is unknown. Even an approved external diagnostic
observed drift. The editor task API is unavailable. No four-hour benchmark was
launched through that known-unstable context. The first operator preflight failed
before native-study/model launch and stopped only its own broker. A stable normal
terminal handoff is prepared and checked; [Spec 053](specs/053-runtime-isolated-confirmation.md)
still requires actual pilot qualification and a new complete confirmation.

## 2026-12-08: interrupted formal campaign and failed-run reporting repair

The [formal study report](results/SELECTED_MODEL_ABLATION.md) preserves the actual
20-slot schedule: 16 closed cases (11 normal returns, one of them claim-invalid,
and five exceptions), one interrupted partial case and three unstarted cases.
The original completion/cleanup receipts are absent; the stopping cause is not
known. Later inspection found the recorded native actors absent and the Docker
Linux engine unavailable. No original status file or clean-shutdown receipt was
fabricated, and no failed or missing cell was rerun or relabelled.

All 115 original frozen code/config/operator/guide files and the prospective
protocol matched exactly before reporting repairs. Fifteen closed cases had
real summaries and merged traces; independent recounts matched every counter,
latency and rate. The queue-exhaustion case lacks both and remains unauditable;
the partial case was not audited. A matching recount does not make failed
measurement controls valid.

[Spec 049](specs/049-failed-run-analysis-provenance.md) repairs the offline reader:
saved failed-run measurements and actual failure metadata feed the same metric
and resource extraction path as normal summaries. Real-file origins/checksums
and the later analyzer identity remain separate from the measured runtime's
identity. Failed controllers always remain ineligible; absent summaries, clocks
or identities remain unknown. Acceptance tests ran red first. Independent
review reproduced and then verified a further regression: malformed controller
siblings must not hide an exact matching failure record.

Final local verification passed **576 broker-free tests and 951 subtests**, Ruff
and editor diagnostics. The analysis acceptance group passed 61 tests and 144
subtests, and independent re-review confirmed the malformed-sibling fix. The
Docker engine was unavailable locally; the seven real-Kafka tests are checked
separately by remote CI rather than claimed as a local integration pass.

The resulting analysis is explicitly incomplete. Three valid W4 observations
each scored 1.5 million measured jobs at 2,500 offered/s, with 58.41–64.62 ms p99;
these are finite operating points, not a complete five-block comparative gain.
The bounded retention check found no recorded valid commit below the retained
log start, so retention clipping is not assigned as the observed failure cause.
Capture/monitoring diagnosis and a separately declared controlled confirmation
remain work for any stronger comparative claim—not more model fitting.

## 2026-12-07: selected 400-tree qualification and closed feasibility ladder

The [selected-model qualification/feasibility report](results/SELECTED_MODEL_SYSTEMS.md)
retains all five executed cases and their independent recounts. The exact
400-tree calibrated bundle passed its 120-second qualification: **300,000
scheduled/sent/ACK/scored/timely**, **100% success**, **61.4891 ms p99**. Both fixed
B64/W1 cases passed controls and the SLO in 20-second measured feasibility
windows; the scalar case's four late results remain visible.

The predeclared control-only transport ladder ran B1 once, then B8 once. B1
left all 50,000 accepted measured occurrences unresolved and was ineligible.
B8 resolved all 50,000 as **expired**, with no scores: control-valid, SLO-failing,
undefined p99 and explicitly not an inference-efficiency gain. The rule therefore
selects T=8 without visiting B16. No failed candidate was retried, no drain/rate
changed, and no SLO/effect was used to choose T. All 114 frozen executable and
operator/guide files remained unchanged; owned brokers stopped and volumes stayed.

The [formal declaration](results/selected-model-protocol-freeze.json) now anchors
that decision to the [four-case configuration](../configs/kafka-selected400-paired-study.json)
and the balanced seed declared before pilots: five blocks, 20 cases, 120-second
warm-up / 600-second measurement / 15-second drain. Its validation rechecked all
112 prior code/config/test/infra/lock files and the exact planned order. This is
a prospective freeze, not completed formal results. Qualification and feasibility
are not pooled into the later paired estimates.

## 2026-12-07: explicit paired metrics and reusable native launch

[Spec 048](specs/048-selected-model-paired-study.md) now has one pure contrast
resolver shared by execution preflight and analysis, with historical baseline
fallback preserved. Named adjacent comparisons pair goodput, per-run scored
p99 and worker-process average cores separately. Missing metrics are not zero;
finite audit-invalid observations remain descriptive, with their reasons and
support. CPU requires verified PID sets, per-PID monotonic counters and two
distinct in-window endpoints. A shared interval calculation retains separate
source/observer costs without double-counting thread-mode monitoring.

The [public native launcher and recipe](NATIVE_STUDY.md) wrap the existing study,
not another benchmark. Original plan/broker captures remain immutable; generated
native environment binding, initial CPU union and final affinity/environment
restoration are explicit. Five static profiles predeclare selected-model
qualification and bounded feasibility; no T-dependent formal plan is chosen
from favourable results.

Acceptance cases ran red before implementation. Independent review subsequently
reproduced a missing-p99-field path that hid valid CPU, and identified omitted
source/observer reporting. Both have regression coverage and independent
re-verification against the closed reference. A Windows CI fixture compared
8.3 and canonical TEMP spellings; canonicalising the fixture fixed that failure
without changing launcher behaviour. Original validation/failure logs remain.

The corrected commit `7bcbd4ee3d6d84d5c2d43ab6e2d8b43e2a3d3556` passed **568 tests**,
including all seven actual-Kafka cases with no skips, at **90.55% combined
coverage**. Ruff and all four Windows/Linux-real-Kafka push/PR checks passed.
All 112 executable/config/test/script/infra/lock/CI files matched before/after
the local run; its owned broker stopped and volume was retained. The separately
declared selected-model workloads do not follow from these test results alone.

## 2026-12-07: qualified native pilot and ten-minute reference

[Specs 046](specs/046-native-runner-environment-ledger.md) and
[047](specs/047-native-poll-pacing-tail.md) add truthful native-host provenance
and an opt-in producer-poll pacing tail. Native masks remain allowances, not
exclusive cores or fabricated cgroups. The tail preserves absolute targets,
original deadlines, cancellation and phase/count checks; its default remains
zero. The [balanced idle calibration](results/NATIVE_POLL_TAIL.md) retains its
roughly one-core CPU cost and does not establish pipeline throughput.

After deterministic acceptance tests and independent review, the unchanged code
passed **541 tests with 90.31% combined coverage**, including all seven real-Kafka
tests, plus Ruff check/format and Windows/Linux-real-Kafka CI. A fresh format-2
ledger bound each later pipeline run; all 95 validated source/config files were
unchanged after execution. Earlier failed runs and their limits remain intact.

The [closed pilot and reference](results/NATIVE_REFERENCE.md) both passed every
existing source, accounting, monitoring, worker and SLO gate. The reference
scheduled, sent, acknowledged and scored **1,500,000 measured requests**, all
within their original deadline, with **59.8112 ms p99**. Its separate in-window
goodput was **2,499.795/s**, not the offered 2,500/s. Independent recount of all
5.4 million trace records matched; capture fully drained with no rejection.
Brokers stopped and raw evidence/volumes were retained.

This finite result applies only to the original **25-tree bundle**. Sampled
measurement-window CPU, coverage gaps, separately charged observer cost, fixed
shared masks and unverified native quota/ancestor limits are published. It is
not maximum capacity, a paired speedup, HTTP/SQLite throughput or larger-model
performance. [Spec 048](specs/048-selected-model-paired-study.md) prospectively
defines that selected model's qualification and the required paired analysis;
no selected-model systems results are implied here.

## 2026-12-07: owned sampler process qualifies a pilot; long input controls remain

[Spec 045](specs/045-process-resource-observer.md) introduces an optional owned
spawned resource observer, reusing the existing complete sampler rather than
dropping process statistics or Kafka lag observations. Source and observer share
the existing source affinity allowance; actual observer CPU/RSS is visible
separately. PID/create-time/mask/source checks, bounded ready/final JSON status,
first complete flushed sample, continued sampling after recoverable errors and
owned finite cleanup are covered. Default thread mode remains unchanged.
Native-host quota/exclusivity is not inferred, and the first-complete startup
wait plus separate-runtime/self-snapshot costs remain part of this intervention.

The [process-observer pilot](results/PROCESS_MONITOR_PILOT.md) passed all existing
source, delivery, monitoring and service controls: 300,000 scheduled/sent/ACKed/
scored, 299,980 timely, 68.30 ms p99 and 0.61 ms source lateness p99. Independent
recount matched; monitoring coverage and observer cost are recorded. This is a
qualifying 120-second observation, not a long certificate or pure-GIL experiment.

The [predeclared ten-minute reference](results/PROCESS_MONITOR_REFERENCE.md)
observed 2,499.72 timely completions/s and 99.9904% sent-cohort deadline success,
but one missed start and three burst-bin violations invalidate its input control.
A 59.66 ms measured foreground source-write span overlaps the large source
lateness episode. The existing queued writer was then tested as a separately
declared intervention: its bounded queue fully drained without rejection and all
other source gates passed, but one final scheduled start was missed. Both failed
results, original limits and unresolved endpoint cause are retained; neither
advanced the formal paired optimisation study.

Functional validation includes actual standard spawning and an actual Kafka
pipeline with a separate observer PID, cost rows and closed terminal status.
Fatal observer cleanup is deferred until owned model workers are reaped and
parent affinity restored; an existing fatal stays authoritative, while an
unreaped observer escalates an ordinary source error with its cause retained.
Full local Windows suite: **512 tests + 703 subtests, 90.08% combined coverage**;
lint/format/editor diagnostics and independent lifecycle/integration review pass.
The implementation commit also passed Windows and Linux/real-Kafka CI. No model
fitting/holdout access, global clock/priority change or weaker gate was used.

## 2026-12-07: readiness latch, matched capture evidence and observer-gap association

[Spec 043](specs/043-collector-readiness-latch.md) removes repeated native
assignment queries after the collector's existing readiness latch. Deterministic
red tests observed three calls instead of one and five instead of three for
initial empty assignments; the one-line guard preserves initial readiness,
polling, validation, timestamps, accounting and cleanup. A native empty-consumer
probe recorded fewer queries/less collector CPU, but did not reproduce the old
multi-second tails and has an explicit realised-order confound.

[Spec 044](specs/044-matched-capture-cpu.md) adds opt-in matched wall/thread-CPU
samples around the real capture component call. Disabled mode uses its original
path. Enabled runs retain failed calls, CPU>wall readings and bounded outliers,
and are always rate/capacity-ineligible. A deterministic concurrent-error red case
exposed over-retention; an error-only lock fixes the shared cap without adding a
successful-call lock. Original exceptions remain authoritative.

The balanced four-pair [capture matrix](results/CAPTURE_ATTRIBUTION.md) conserved
all admitted frames, but some workload-fidelity gates failed. Coarse Windows CPU
updates produced zero CPU on all retained sub-millisecond wall tails; no zero-cost,
off-CPU-fraction, disk-latency or GIL-causation claim is made from those readings.
The unprofiled [latched pipeline diagnostic](results/LATCHED_SOURCE_DIAGNOSTIC.md)
sent/ACKed/scored all 300,000 measured requests within deadline (60.52 ms p99),
without monitoring/clock/worker errors. It still failed 89 ten-millisecond burst
buckets, so it remains control-invalid and did not advance the long studies.

A post-hoc exact source-spool/resource audit links all 125 gaps over 4 ms,
including all 121 over 10 ms, and all 89 bad burst buckets to pre-lag process-stat
windows covering only 1.8181% of measurement time. This is association, not proof
of one native call's causal contribution. Pinned Windows library code retains
the GIL through system-wide thread-count snapshots; preserving those observations
in an owned sampler process is the next controlled intervention, not dropping
observability or relaxing gates. The warm-up-only 22.7 ms source write is not used
to explain measured bursts.

Full local Windows validation with real Kafka: **482 tests + 697 subtests,
90.87% combined coverage**; lint/format/whitespace and editor diagnostics pass.
Independent code/spec/counter reviews found no blocker. Executable sources were
frozen during all timed probes; raw outputs, failures and owned broker volumes
remain preserved, and the brokers were stopped. No ML fitting/holdout access or
global clock/priority/kernel change was made.

## 2026-12-07: bounded clock preflight and opt-in prepared source encoding

[Spec 041](specs/041-clock-coherence-preflight.md) adds a model/Kafka-free
`clock-doctor` CLI with exact integer read brackets, category counters and their
distinct anomalous-sample union, bounded event retention, exclusive output,
source seals and explicit incomplete/failed observations. A no-anomaly sample
window never certifies future stability. CLI inference/training imports are lazy;
a fresh-process test forbids importing modelling/Kafka dependencies on this path.

Actual Windows sampling first exposed an instrumentation error: CPython 3.12's
`monotonic_ns` used coarse GetTickCount64, unlike the benchmark's high-resolution
performance counter. Eight observed-red acceptance cases preceded the correction
to `perf_counter_ns` and conservative advertised-resolution interval padding.
Direct backward epoch/interval checks are unchanged. The corrected 120 s probe
retained 59,947 samples with no observed anomalies; the earlier output remains
preserved as a diagnostic clock-resolution mismatch, not evidence of epoch
reversals. Thirty-five focused clock cases passed.

[Spec 042](specs/042-prepared-replay-job-features.md) adds immutable normalized
feature bytes, fresh per-occurrence identity/deadline validation, canonical wire
byte parity and the shared 1 MiB envelope bound. The replay corpus is checked
with the existing schema validator without allocating an unused sparse matrix.
An explicit opt-in mode has a 256 MiB canonical cache-byte cap, separate from
total RSS. Study/controller/source/analysis preserve the actual mode; missing or
mismatched modes cannot certify comparisons. The old per-record path remains
the default. Adversarial strings, normalization, mutation, byte limits, aggregate
cap equality, early rejection and original deadlines have acceptance coverage.

The [unprofiled component result](results/SOURCE_ENCODING.md) retains five paired
blocks on 1,000 real 39-feature templates: median prepared/ordinary process-CPU
ratio 0.3077, with preparation costs and all observations included. No model was
scored. The separately [predeclared prepared/split diagnostic](results/PREPARED_SOURCE_DIAGNOSTIC.md)
completed against a fresh real broker but failed source/delivery/monitoring/SLO
controls. Four normal worker exits and absent clock-order errors did not turn
that into a pass. Independent recount matched its 1,266,467 trace lines, including
88,299 unresolved accepted outcomes. No long reference or causal paired pipeline
study was advanced, and no original failure was deleted or pooled into success.

Full local Windows validation, including actual prepared replay through Kafka:
**468 tests + 697 subtests; 90.78% combined coverage**. Ruff lint/format and whitespace
checks pass; independent clock/wire/integration/report reviews found no blocker.
The implementation commit's Windows and real-Kafka Linux GitHub checks passed;
report-only follow-up checks are recorded with the PR. No real-data ML fitting or
holdout reevaluation was repeated. No global clock or kernel settings changed.

## 2026-12-07: Linux pilot fails; exact clock audit and stopping rule retained

The [frozen Linux pilot](results/LINUX_REFERENCE_PILOT.md) ran at 2,500 planned
starts/s for 120 s measurement after 120 s warm-up. Its measured sent cohort had
299,995 acknowledged/timely scores and 53.61 ms p99; five starts were unsent and
10/100 ms source burst limits failed. Worker exits `[1,1,0,2]`, failed batch
diagnostics and two warm-up clock-accounting violations also invalidate the run.
All 268 lag observations completed without errors, but this cannot override the
failed execution controls. The independent Node recount matched all measured
counts, rates and latency statistics across 1,800,006 raw trace lines.

An exact-integer post-hoc audit found direct backward epoch readings with no
backward monotonic readings, including an episode inside the failed worker batch.
A separate 120 s standard-library-only probe reproduced backward epoch samples
on both CPU groups without Kafka/model inference. Its overlapping-category
truncation-flag bug is explicitly disclosed; raw output is unmodified and all
individual counters reconcile to the retained events. Neither diagnosis attributes
the responsible host/guest clock component or changes the deadline contract.

The [computed report](results/linux-reference-pilot.json) retains source/model/
protocol/broker hashes, failure status, independent accounting and bounded clock
findings. Raw traces/logs and volumes remain locally preserved; the owned broker
was stopped. The prospective valid-pilot prerequisite was not met, so the long
reference and paired study remain unexecuted, not quietly rerun or labelled done.
No expanded-ML training or holdout evaluation was repeated.

The implementation's GitHub Windows and real-Kafka Linux checks both passed
after two test-only portability corrections: explicit/omitted false Compose
fields and canonical Windows temporary-junction paths. Runtime source remained
unchanged during the pilot. Application/CV wording was outside this increment.

## 2026-12-07: publish the platform and freeze Linux reference controls

The foundation, expanded ML evaluation and reviewed capture checkpoint were merged
into `main` through PRs 2, 1 and 3 respectively, retaining their ancestry and
historical failed measurements. Further work uses `feat/linux-reference-validation`.

Specs [038](specs/038-linux-reference-runner.md),
[039](specs/039-study-environment-controls.md) and
[040](specs/040-linux-process-placement.md) establish one optional Linux reference
deployment and stronger comparison controls, without changing model inference,
pacing, TTL, accounting, source-fidelity thresholds or the SLO. Source/data/bundles
remain read-only; trace output uses a native Linux volume at `/output`. The broker
retains its pinned image, two-CPU quota, 2 GiB limit and RF=1 development scope.

Pre-import source/worker affinity is checked against actual cgroup CPU availability
and stable complete live-thread snapshots. Captured broker evidence is raw-byte
hashed, anchored in each study plan and checked before every scheduled run and
after execution. Comparative analysis validates shared numeric controls with the
same benchmark validator and accepts declared treatment differences only against
their own cases. Missing, malformed, changed or heterogeneous controls keep finite
metrics descriptive but cannot certify a comparison.

Observed red phases covered absent deployment files, missing TLS trust, shared
control/runtime mismatches, replacement of a frozen broker fingerprint, matching
malformed phases/endpoints and nonfinite metadata poisoning the report writer.
The actual initial container launch also exposed an invalid nested output mount
under the read-only source; `/output` resolved it. A trusted public local CA was
supplied only as an optional temporary BuildKit secret, with TLS verification and
locked dependency hashes retained. No certificate or downloaded cache was committed.

Actual Linux preflight verified Python 3.12.7, source provenance, source/worker/
broker CPU allowances, finite quota/memory limits and native output storage.
The original 25-tree bundle produced identical probabilities on the same 32
systems-fixture rows on Windows and Linux (maximum absolute difference zero).
These are functional/resource checks, not a sustained-throughput result; no ML
final-test inference or model fitting was repeated.

Final Windows validation with the real broker: **417 tests + 653 subtests passed,
90.67% combined line/branch coverage**. Ruff lint/format and whitespace checks pass.
The initial full Windows/Linux runs passed their tests but missed the unchanged
90% coverage gate by a fraction; meaningful malformed-evidence and CPU/TID boundary
cases were added, rather than lowering the floor. Independent reviews covered
placement, environment comparison and the finite expanded-ML evidence. The
[operational guide](LINUX_REFERENCE.md) separates preflight from gated pilot,
sustained reference, randomized paired study and post-run extraction.

## 2026-12-06: expanded ML evaluation completed

The user advanced this offline study before serving certification. The original
protocol/sample hash remains `cccaa485fcdc4e18207fd5796b981e3a0896b5ee13b3e19cadcd432093f02914`.
All 16 pinned shards were verified and 800,000 label-independently sampled records
prepared. Three LR and twelve XGBoost trials completed with no discarded failures;
selection/calibration used 500,000 development rows and 770.03 process-CPU seconds.
Exactly one final generation-scoped evaluation used 300,000 future rows.

[Results](results/EXPANDED_ML.md) include every trial, per-day/shard metrics,
supported reliability diagrams, six-shard paired conditional bootstrap intervals
and exact selection/data/model/code hashes. Point differences are small and their
intervals cross zero; fixed sigmoid calibration has mixed temporal effects. Search
boundaries and the lack of retraining/population uncertainty remain explicit.
The 400-tree bundle has no transferred serving-capacity claim.

Specs 032–034 split fit/tune/calibration from final evaluation, anchor exact
selection bytes and hash the same role bytes parsed. Native and API paths share
scoring logic; cached CSR scoring avoids repeated trial hashing. Schema fitting
now validates values without constructing a spare full sparse matrix. Red phases
were observed for missing modules/helpers, unused-hashing regression and CLI
interfaces; mutation/failure/re-evaluation guards are covered by local fixtures.

Full local validation: **350 passed + 516 subtests**, actual Kafka included,
**90.32% combined line/branch coverage**. Ruff lint/format pass on 59 Python files.
The published implementation baseline's GitHub Windows and Linux/Kafka checks
passed; the new feature PR's checks are tracked separately. Real-data/model caches
remain ignored; only source, computed reports and figures are committed.

## 2026-12-06: current tested checkpoint — specs 023–031

Current production fingerprint:
`dfb6d05a310856a9830f7606b8a7da8b72403a26a1b1c1cc80a2bb61e7a60532`.
The complete local suite passed **321 tests plus 484 subtests**, including real
Kafka integration, with **90.35% combined line/branch coverage**. Ruff lint/format
passed across all 54 Python source/test/script files. Remote CI has not run here;
the latest editor-wide diagnostics RPC did not complete, so no new IDE/type-check
certification is implied.

Implemented: stage/native telemetry, strict source/observer controls, independent
failure-cohort and worker analysis, genuine HTTP open-loop load tooling, immutable
manifest-driven sampling and bounded experimental audit capture. Shared feature
conversion/scoring/wire/delivery logic remains single-sourced. No follow-up data
or future test labels were acquired; no expanded-model training/evaluation ran.

Executed evidence:

- [Instrumented diagnostic](results/INSTRUMENTED_DIAGNOSTIC.md): all 299,999 sent
  measured events timely, p99 62.9892 ms, but source control failed.
- [Randomized writer pair](results/AUDIT_WRITER_COMPARISON.md): both arms sent and
  scored 300,000 measured events timely; neither passed constant-arrival controls.
  This is a single exploratory pair, not a causal speedup estimate.
- [Ten-point HTTP sweep](results/HTTP_EXPLORATORY.md): actual single-candidate
  client outcomes, retained overloads and one missing source slot. Its 20 s
  points are not sustained or resource-certified capacity.
- [Queued capture failures](results/QUEUED_CAPTURE_FAILURES.md): v4 and v5 aborted
  with sticky capacity failures. All admitted trace frames drained, but rejected
  capture remains invalid. The foreground mode remains default.

Independent review found and regressed fatal-exception masking by reporting,
actor restart after failed startup, missing telemetry fields, and k6 scenario
boundary overscheduling. Lifecycle doubles now stub host metadata: globally
mocking subprocess creation could otherwise intercept CPython's cold Windows
platform probes. The cold real-broker smoke now uses a generous 5 s functional
TTL/drain; timed research profiles still use 250 ms. These functional fixture
changes do not relax production or benchmark gates.

A clean local Git clone was installed into its own Python 3.12.7 environment using
the locked **offline** dependency cache. Initial checkout checks passed 34 tests
and 34 subtests, with one sandbox-only pytest cache-rename warning. After a clean
fast-forward to `278c767`, 37 selected end-to-end/sampling/audit/HTTP tests and 43
subtests passed with cache disabled; tracked files stayed clean and the source
fingerprint matched the current tree byte-for-byte. This proves a local Windows
checkout/environment path, not GitHub CI, a Linux benchmark or a new data result.

**Current blocker:** source/capture fidelity. Do not run a long certification or
expand model scope merely because some short cohorts meet the service deadline.
The next reference should also isolate broker state from accumulated test topics.

## 2026-12-06: instrumented controls and HTTP load milestone

The new code fingerprint is `00a62f2199dd260b9f9e7938a854af17c6ecd6b7cd9bd0c9a357ac7f8964a710`.
Root's complete Windows/Python 3.12.7 suite passed **281 tests plus 441 subtests**,
including the actual Kafka fault/replay suite, at **90.55% combined line/branch
coverage**. Ruff lint/format and editor diagnostics passed. Remote CI is still
not claimed to have run.

- [Spec 023](specs/023-worker-stage-diagnostics.md): optional shared-model timing,
  per-consumed-batch spans, bounded native statistics and visible diagnostic I/O
  failures. Real-model prediction parity and ACK-before-commit invariants remain.
- [Spec 024](specs/024-arrival-and-observer-controls.md): prospective scheduling
  and burst controls; fresh bounded batched Admin lag queries; closed worker
  diagnostics gate verified against PID/bundle/conservation and minimum native
  role presence. Collector overhead histograms remain deferred.
- [Spec 025](specs/025-http-open-loop.md): separate single-candidate HTTP k6
  harness, offline semantic parity, all-intended denominator, dropped/interrupted
  work and invalid clocks exposed. HTTP remains 100 ms; Kafka remains 250 ms.
- [Spec 026](specs/026-coarse-trace-diagnostics.md): exact-integer retrospective
  attribution executed on the complete original soak; see the
  [diagnosis](results/FAILURE_ATTRIBUTION.md), not a new capacity result.
- A [metadata-only ML manifest](ML_FOLLOWUP.md) freezes a bounded 800k-row future
  comparison. New data acquisition/trial orchestration and final test evaluation
  remain pending stable serving, not falsely reported as completed research.

Missing-module/CLI red phases were observed for worker telemetry, arrival rules,
coarse attribution and diagnostics flag propagation. Independent review added
regressions for malformed evidence, clock/callback ordering and HTTP interrupted
metric emission. The HTTP agent's first recorded red run was a misconfigured
Node mock, not a claimed preimplementation execution. During integration a
functional API fixture timed out on the shared host at the production 100 ms
default: functional fixtures now explicitly allow 2 s, while controlled timeout
tests keep their explicit 20 ms budgets. A Kafka functional test now checks
delivery accounting without requiring the host to pass a performance gate.
**No production deadline or benchmark acceptance threshold was loosened.**

The initial implementation/evidence baseline is locally committed. LF checkout
rules preserve source-byte fingerprints across fresh Windows/Linux checkouts.
New diagnostic and HTTP executions are recorded separately after code freeze;
twenty-second HTTP points are exploratory, not sustained-capacity certificates.

## 2026-12-06: streaming implementation and experimental package completed

The frozen production-source fingerprint is `4980b1de0bbf071d2316bdbc5a4552a0ffca6c17c72215db4cbe83915a4e305c`. The last full local suite passed **218 tests plus 380 subtests**, including real Kafka acceptance/fault tests, at **90.19% combined line/branch coverage**. Lint and formatting checks passed. The configured remote Windows/Linux CI jobs are not claimed to have executed.

All **twenty predeclared comparison trials** completed, with every result retained. Five passed their composite control gates; four also met the study's deadline SLO in their individual 20-second windows. One interrupted pre-publication attempt was archived, and the original schedule resumed unchanged after approximately 13 hours 18 minutes. Host conditions were nonstationary, so aggregate comparisons and paired intervals are descriptive rather than clean algorithm-effect estimates.

The separate **600-second run sent and acknowledged all 1,500,000 measured requests**. Every acknowledged input reconciled to a scored output (1,420,796) or explicit expiry (79,204), with zero missing/unknown/duplicate result identities. An independent streaming recount of the full 2.12 GB trace reproduced the counts and latency quantiles.

Observed window goodput was **2,305.89 timely predictions/s**. However, deadline success was **92.237%**, and p99 conditional on scored results was **305.4841 ms**: the declared 99% / 250 ms SLO failed. Twelve monitoring RPC errors separately failed the composite experiment-control gate. This is a completed contention test, **not** clean SLO-compliant capacity certification. No 12% reliability improvement or robust causal speedup is claimed.

The [streaming results report](results/KAFKA_STUDY.md), [public machine-readable summary](results/KAFKA_STUDY.json) and exported figures preserve the successes, failures, accounting boundaries and limitations. [Streaming operations](STREAMING.md) documents the actual CLI workflows. Raw observations, source/lock snapshots and interruption/recovery journals remain locally under ignored artifact directories.

The optional independent Node trace auditor is outside the measured Python kernel. Its five acceptance tests and three subtests passed; the frozen script also matched the complete 4,575,000-line soak trace, independently of the Python summary implementation. This is additional focused verification, not a claim that remote CI ran or that the failed SLO passed.

Next capacity-validation step: rerun the same frozen soak on an otherwise quiescent reference host, preserving failed attempts. HTTP throughput, SQLite write capacity, replicated broker resilience and production auction/revenue claims remain unverified.

### Historical implementation-stage notes

Real Apache Kafka 4.4.0 was brought up from the pinned image in the development compose profile (RF=1, two-CPU quota, 2 GiB memory, named storage volume). Strict wire envelopes, serial vector-batch scoring, safe output-before-input-commit ordering, a durable SQLite collector, an open-loop replay harness, process/resource supervision, block-randomized studies and run-level analysis were implemented incrementally in specs 008-021. The following paragraphs retain the earlier diagnostic history, not current pending-work claims.

Real-broker checks have passed for mixed valid/expired/invalid/poison records, output failure without offset commit, replay after output acknowledgement, success followed by expiry, abrupt worker process exit before commit, and collector failure after SQL commit. Shared client settings now explicitly use IPv4 for the loopback development broker and a consistent classic/cooperative consumer assignment protocol; real integration found both issues that mocks missed.

The initial 500/s diagnostic monitored a Windows Python redirector instead of its actual inference child. Raw files are retained under the ignored local artifact directory with a resource-audit correction, and that run is excluded from controlled comparisons. Readiness now verifies the scoring PID belongs to the launched process tree, pins that actual process, and monitors it. A later 500/s diagnostic has verified actual-worker resource data.

A two-case 2,500/s exploratory pilot observed over 2,400 unique timely scores/s, but its **strict control-validity flags are false**: the source missed 13/33 intended starts at the measurement boundary. No acknowledged inputs were unexplained. These pilots are retained as invalid-for-requested-load controls, not silently accepted as sustained-capacity evidence. Source scheduling showed 100-150 ms pauses and is being diagnosed before the repeated study. No validity threshold has been relaxed to obtain a result.

The installed confluent-kafka C timeout helper truncates submillisecond poll waits to integer milliseconds; the original source wait could therefore busy-poll at high rates. Subsequent source-only diagnostics linked a 65.6 ms cyclic-GC pause to a missed measurement boundary. The revised harness uses explicit high-resolution pacing and bounded source-audit GC suspension, restoring prior GC state; worker GC and deadline/goodput definitions remain unchanged. Completed repeated/soak results are recorded above.

## 2026-12-05: working real-data modelling and HTTP bidding slice

### Implemented and executed

- Project-local CPython 3.12.7 virtual environment, installable CLI, pinned dependency resolution in the lockfile, Ruff checks and a Windows/Python 3.12 CI definition.
- [Spec 002](specs/002-data-audit.md): strict canonical data validation, same-pass fingerprints, explicit chronological splits and public training-path safeguards. Direct Record construction cannot bypass label/type rules; training rejects overlapping periods and repeated IDs.
- [Spec 003](specs/003-training-and-bundle.md): one read-only feature schema and sparse hashed transform for LR/XGBoost, tune-only model selection, separate sigmoid calibration and checksum-verified native/numeric bundle export. No pickle. Shared artifact fingerprints and fixtures avoid duplicate implementations.
- [Spec 004](specs/004-bounded-prediction-api.md): load/warm once, bounded native inference outside the event loop, fail-fast admission, safe timeout lifetime and sanitized validation/errors.
- [Spec 005](specs/005-criteo-acquisition.md): four pinned official day shards downloaded and verified, then 40,000 canonical records exported. Completed acquisitions are immutable and reuse verifies data, source caches and provenance.
- [Spec 006](specs/006-simulated-value-bidding.md): integer micro-unit simulated bidding, rounding/cap/floor rules, and a single-candidate bid endpoint sharing the prediction executor/admission path.
- [Spec 007](specs/007-cli-workflow.md): acquire/audit/train/predict/serve workflow, source provenance check before training, and refusal to overwrite audit/model results.

### Validation evidence

Selected local environment: Windows, CPython 3.12.7, uv 0.13.5; exact packages are locked. Final local suite: **93 tests passed plus 248 subtests**, with **92% combined line/branch coverage**. Ruff lint and format checks passed across all source/tests. Test fixtures train real tiny models but never supply research metrics; acquisition tests use local Parquet and no network.

Root captured preimplementation missing-module failures for the data/model/API/bidding increments, and a second red phase for data-bypass regressions. Acquisition tests were written first but the first root execution already observed green; no preimplementation execution failure is claimed for that increment. CLI integration tests exercise the real subprocess entry path. Independent reviews identified and fixed schema mutation, source-pair inconsistency, metadata bypasses, and timeout-slot lifetime risks.

A separate real Uvicorn process loaded the Criteo pilot bundle. Loopback health, actual HTTP/offline probability parity, simulated bid arithmetic, immutable bundle identity and OpenAPI routes all passed. It was stopped after verification. This was a functional smoke check using a 5,000 ms local correctness budget, not a latency or load benchmark. No browser UI exists, so Playwright was not needed.

The new CI workflow mirrors the local lint/format/test checks and requires at least 90% combined coverage. It has not yet run on GitHub; Linux and other Python runtimes are not certified here. Editor problem scans are supplementary, not a claim of strict static type verification.

### Real-data result

The [pilot report](results/CRITEO_PILOT.md) and its [machine-readable evidence](results/criteo-pilot.json) retain the exact source revision, four shard hashes, input checksum, split counts, effective parameters, runtime versions and source-file hashes. LR held-out log loss was **0.132502**, raw XGBoost **0.135509**, calibrated XGBoost **0.135212**, constant **0.143057**. LR is ahead on this convenience pilot; no artificial XGBoost superiority or 12% claim is made.

Data and models are stored locally in ignored directories and can be regenerated. This is a day-separated, sampled-domain pilot with point estimates, not full-dataset or representative production evidence. A consistency rerun after validation/provenance hardening produced identical test log losses; it is not an independent replicate.

### Remaining milestones

Kafka consumers/producers, durable result collection, replay failure integration, batch/worker ablations, Prometheus instrumentation and open-loop sustained-load evidence remain unimplemented. Model capacity and API request capacity are not measured yet. No strict distributed spend/budget enforcement or real exchange integration exists.

Next: specify and implement Kafka scoring around the existing shared bundle, verify acknowledgements/offsets/replay against the accounting contract with a real broker, then profile before claiming a model-scoring bottleneck or adding parallelism.

## 2026-12-05: programme fit and first spec-driven increment

The following records the earlier increment's state, before the working slice above.

Confirmed target courses: Imperial Computing (AI and ML) and UCL Machine Learning; applicant already studies BSc AI at KCL. [Portfolio assessment](ADMISSIONS_FIT.md) records why this is a focused complement to the existing CV, not another broad ML research project.

### Spec 001: result-accounting foundation

- Specification: [deadline and result accounting](specs/001-result-accounting.md).
- Implementation: [accounting module](../ctr_platform/accounting.py).
- Acceptance suite: [accounting tests](../tests/test_accounting.py).
- Environment: selected existing CPython 3.12.7 on Windows. Initial automatic selection was 3.15.2; no claim of ML-library compatibility was inferred from it. No dependencies installed for this increment.
- Red phase: the initial acceptance run failed with `ModuleNotFoundError: No module named 'ctr_platform'`, before the package existed.
- Green phase: 19 test methods passed after implementation. Two read-only independent reviews found no correctness issue against the spec; review suggestions expanded expired-record mismatch coverage and zero-probability conflict cases.
- Boundaries: exact deadline inclusion, late completion, original-budget arithmetic, immutable records, invalid probabilities, duplicate scores, mixed score/expiry outcomes, iteration-order invariance and metadata/integrity failures.
- Pylance-specific tools were not available in this session; validation uses actual runtime tests, not a claim of completed static type checking.

### Requirement-to-test traceability

| Requirement | Acceptance test(s) |
|---|---|
| ID-1 | Nonblank identity; wrong run/event/bundle rejection |
| TIME-1 | Integer timestamps, positive TTL, immutable records |
| TIME-2 | Remaining budget uses original emission; changed original deadline rejected |
| TIME-3 | Before/at/after deadline; late duplicates stay late |
| OBS-1 | Finite bounded probability; valid outcomes/times; expiry validation |
| AUDIT-1 | Wrong identity and original deadline, for scored and expired records |
| AUDIT-2 | Pending, expiry-only, success then expiry, late score after expiry |
| AUDIT-3 | Duplicate counts, mixed outcomes and all permutations |
| AUDIT-4 | Conflicting probabilities, including zero, in both orders |
| AUDIT-5 | Documented caller responsibility; no persistence implemented |

### What this does not prove

No trained CTR model, FastAPI service, Kafka worker, durable sink or capacity benchmark exists yet. Supplied timestamps do not establish clock synchronization. In-memory reconciliation is not durable delivery. Model probability tolerances and wire serialization need their own future contract. The 12% figure remains unsupported.

### Next increment

Validate a permitted timestamped data source and create a small reproducible audit/split manifest, followed by a genuine baseline and offline/batch parity. Data acquisition is still subject to the explicit access gate in the [research plan](RESEARCH_PLAN.md). Do not build an adaptive scheduler or add infrastructure until there is a real model and a measured bottleneck.
