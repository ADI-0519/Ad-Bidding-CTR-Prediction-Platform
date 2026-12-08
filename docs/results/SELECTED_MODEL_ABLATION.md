# Selected-model ablation: interrupted formal study

**The planned five-block, 20-case study did not complete.** Four blocks have 16 closed journal records: 11 normal returns, including one claim-invalid return, and five exceptions. The fifth block has one interrupted partial attempt and three unstarted cases. These are retained outcomes, not a clean, completed paired speedup experiment.

The frozen **400-tree calibrated XGBoost** model nevertheless has actual ten-minute, control-valid operating points at 2,500 planned starts/s. In particular, three closed W4/vectorized/B64 runs have scored-result p99s of **58.4107, 64.6218 and 61.2401 ms**, with the middle run's **42 late scored outcomes** retained. This does not establish a causal parallelism gain, maximum capacity, state of the art or an operational reliability percentage.

The bounded public [machine-readable report](selected-model-ablation.json) contains the complete 20-slot inventory, per-run metrics, audit results, provenance seals and postmortem conclusions. Its `local_archive_path` fields identify retained ignored artifacts, **not public downloads**. Large logical-ID arrays, raw observations and giant audit reports are not copied into the public JSON.

## Prospective design and unchanged serving policy

The [predeclared protocol](../specs/048-selected-model-paired-study.md), [prospective freeze](selected-model-protocol-freeze.json) and [formal configuration](../../configs/kafka-selected400-paired-study.json) specified five randomized blocks, seed **20261665**, and these adjacent treatment-minus-comparator contrasts:

| Contrast | Comparator | Treatment |
| --- | --- | --- |
| Transport batching | Scalar/W1, consume cap 8 | Scalar/W1, cap 64 |
| Vectorization | Scalar/W1, cap 64 | Vectorized/W1, cap 64 |
| Parallel workers | Vectorized/W1, cap 64 | Vectorized/W4, cap 64 |

Cap 8 was selected prospectively by the **control-only** feasibility rule, despite its short-pilot SLO failure; cap 16 was not run. The [qualification and feasibility results](SELECTED_MODEL_SYSTEMS.md) remain separate and are not pooled into these formal observations. Transport batching includes ACK/commit amortization, not just fetch size. Consume caps are not promises of realized inference batches.

Each formal case planned **120 s warm-up, 600 s measurement, 15 s original drain**, 2,500 starts/s and **250 ms original TTL**. Other controls remained prepared source encoding, 5 ms consumer wait, queued capture with 1 MiB stream buffers, process monitoring, one native inference thread and a 500,000 ns source polling tail. Source/collector/capture and its observer share Windows logical CPUs `[8,10,12,14]`; all workers share `[0,2,4,6]`, including W4. Affinity allowances are neither exclusive physical cores nor quotas. Source polling/capture cost is not worker-model CPU.

The model is the previously selected 400-round, depth-4 calibrated XGBoost bundle, not the earlier 25-tree reference. Its predictor remains `sigmoid(0.9748222231864929 * raw_margin - 0.02146497741341591)`. Bundle ID is `5e364e27365a19ffee10461df33066615a399369845fe62bfde42f169161681b`; the existing [ML execution evidence](ml-expanded-v1/execution.json) supplies model/selection seals. Replay remains the 40,000-row source, SHA256 `9398361a3454c19852515b5c8e605f02bf0c28eeaf026bb5cd0a70ff0a511d6e`, with 45 total occurrences per source row including warm-up per intended full run. Replays are not independent new impressions or new ML-quality evidence. No fitting, feature work, recalibration, model/data rehash or held-out-label read was performed for this report.

## What actually closed

Ordinals are one-based schedule positions; blocks are one-based, while archived repeat suffixes are zero-based. **Ten claim-valid normal returns do not mean ten SLO passes**: only five of those ten observations meet the unchanged timely/p99 SLO. That count is not a reliability estimate. Comparator SLO failures remain in the report and are not filtered out.

| Ordinal | Block | Case | Recorded disposition |
| --- | --- | --- | --- |
| 1 | 1 | Vectorized/W1/B64 | Completed, claim-valid, SLO met |
| 2 | 1 | Scalar/W1/B64 | Completed, claim-valid, SLO not met |
| 3 | 1 | Vectorized/W4/B64 | Completed, claim-valid, SLO met |
| 4 | 1 | Scalar/W1/B8 | Completed, claim-valid, SLO not met |
| 5 | 2 | Scalar/W1/B64 | Completed, claim-valid, SLO not met |
| 6 | 2 | Vectorized/W1/B64 | Exception: observer terminal sampling; claim-invalid |
| 7 | 2 | Scalar/W1/B8 | Exception: audit queue exhausted; no closed summary |
| 8 | 2 | Vectorized/W4/B64 | Exception: observer terminal sampling; claim-invalid |
| 9 | 3 | Scalar/W1/B8 | Exception: observer terminal sampling; claim-invalid |
| 10 | 3 | Vectorized/W1/B64 | Exception: observer terminal sampling; claim-invalid |
| 11 | 3 | Vectorized/W4/B64 | Completed, claim-valid, SLO met |
| 12 | 3 | Scalar/W1/B64 | Completed, claim-valid, SLO not met |
| 13 | 4 | Vectorized/W4/B64 | Completed, claim-valid, SLO met |
| 14 | 4 | Scalar/W1/B8 | Completed, **claim-invalid**: 74 unresolved ACKed inputs |
| 15 | 4 | Scalar/W1/B64 | Completed, claim-valid, SLO not met |
| 16 | 4 | Vectorized/W1/B64 | Completed, claim-valid, SLO met |
| 17 | 5 | Scalar/W1/B64 | Interrupted partial; no summary, experiment or closure journal |
| 18 | 5 | Vectorized/W4/B64 | Not started |
| 19 | 5 | Vectorized/W1/B64 | Not started |
| 20 | 5 | Scalar/W1/B8 | Not started |

The five exceptions are not deleted or retried. Four have real failed-run measurement summaries; ordinal 7 does not. Ordinal 14's normal return has valid arrival controls but invalid delivery accounting: **0 scored, 1,499,926 expired and 74 unresolved**, not 1,500,000 expired. Its p99 is null. Ordinal 9 likewise has **0 scored, 249,769 expired and 1,250,231 unresolved**; its missing p99 is not zero. Ordinal 6 has 80,186 unsent and 483,206 unresolved acknowledged measured inputs. Ordinal 8 has 13,422 unsent. All remain measurement/control failures even where arithmetic can be recounted.

### Actual ten-minute W4 operating points

Each row below scheduled, sent and acknowledged 1,500,000 measured occurrences, scored all of them, had zero expired/unresolved outcomes, and retained clean original controls. The conditional scored-latency population and in-window goodput are separate from cohort deadline success.

| Ordinal / block | Scored p99, ms | Late scored | Timely / sent | In-window timely completions | In-window timely goodput, /s |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3 / 1 | 58.4107 | 0 | 1,500,000 / 1,500,000 | 1,499,979 | 2,499.9650 |
| 11 / 3 | 64.6218 | **42** | 1,499,958 / 1,500,000 | 1,499,924 | 2,499.8733 |
| 13 / 4 | 61.2401 | 0 | 1,500,000 / 1,500,000 | 1,499,972 | 2,499.9533 |

These are qualified observed operating points for this frozen model and finite replay, **not qualified paired gains**. A valid W4 row does not erase failed W4 ordinal 8. A low worker CPU value while inputs expire or remain unresolved is not equal-service inference efficiency. Goodput at fixed offered rate is ceiling-limited; near-ceiling results do not reveal spare capacity.

## Paired analysis and uncertainty

The revised offline analysis reports **`evidence_complete=false`, `controls_unknown=true`, `controls_consistent=false`**, and no original controller completion status. Its incomplete/failed-run handling retains real failed measurement summaries while preserving controller failures. Nothing below upgrades those failures or reconstructs an original clean-close receipt.

| Case | Planned | Observed finite goodput | Control-valid | Invalid | Incomplete |
| --- | ---: | ---: | ---: | ---: | ---: |
| Scalar/W1/B64 | 5 | 4 | 4 | 0 | 1 |
| Vectorized/W1/B64 | 5 | 4 | 2 | 2 | 1 |
| Vectorized/W4/B64 | 5 | 4 | 3 | 1 | 1 |
| Scalar/W1/B8 | 5 | 3 | 1 | 3 | 1 |

Ordinal 7 is invalid without a finite measurement summary, so the B8 observed and invalid counts intentionally do not sum like mutually exclusive run dispositions. The fifth planned repeat is incomplete for every case; three cells were never started.

**DESCRIPTIVE ONLY: all available finite pairs, including invalid controls.** Every contrast planned five pairs. The following means and conditional 95% Student-t intervals are not qualified algorithm gains, even when an interval excludes zero. `Available / valid` counts differ; no valid-only subset or request-level sample size is substituted.

| Contrast | Metric; treatment minus comparator | Available / valid pairs | Mean difference | Conditional 95% interval |
| --- | --- | ---: | ---: | --- |
| Transport batching | **Worker average CPU cores (primary)** | 3 / 1 | +0.636550 | [+0.146705, +1.126395] |
| Vectorization | **Worker average CPU cores (primary)** | 4 / 2 | -0.509564 | [-0.880413, -0.138714] |
| Parallel workers | **Worker average CPU cores (primary)** | 4 / 2 | +0.376188 | [+0.294922, +0.457455] |
| Transport batching | Scored-result p99, ms | 1 / 1 | +26.3193 | Undefined: one finite pair |
| Vectorization | Scored-result p99, ms | 4 / 2 | -170.0836 | [-295.6915, -44.4757] |
| Parallel workers | Scored-result p99, ms | 4 / 2 | +15.2738 | [-54.8863, +85.4338] |
| Transport batching | In-window timely goodput, /s | 3 / 1 | +1,718.7494 | [+1,212.0712, +2,225.4277] |
| Vectorization | In-window timely goodput, /s | 4 / 2 | +46.1183 | [-2,126.1627, +2,218.3994] |
| Parallel workers | In-window timely goodput, /s | 4 / 2 | +324.8154 | [-529.1674, +1,178.7983] |

The JSON retains every finite paired value, difference, validity flag, score support, CPU endpoint interval, missing repeat and original unit. For transport CPU/goodput, blocks 2 and 5 are missing; for transport p99, blocks 2–5 are missing. Vectorization and parallelism lack block 5 for every metric. B8's mostly expired/unresolved workload is not service-equivalent to B64, and the large parallelism goodput difference in failed block 2 is not a clean parallelism benefit.

The planned experimental units are five blocks, not millions of requests. Only four blocks closed, and some contain failed or claim-invalid cases. Finite observations from invalid controls must remain available **descriptively**, never selected away into a favourable valid-only effect. The report must retain metric-specific planned/available/valid pair counts, missing blocks, original units and raw paired differences. Missing scored p99 is not imputed as zero, infinity or the TTL; missing CPU does not erase available goodput.

Conditional Student-t intervals assume independent approximately normal block effects and do not remove drift or systematic bias. They are descriptive small-block summaries, not certification of a completed or controlled causal experiment. Per-contrast intervals are not joint familywise evidence across three contrasts. CPU is aggregate worker-process average cores over actual valid in-window sample intervals, not CPU per prediction or pure inference cost. Endpoint PID identity, nondecreasing per-PID counters, sample spans and separate source/observer costs are retained in the JSON; no interpolation to missing measurement boundaries is used.

## Independent recount and preservation

After confirming the recorded actors were absent, **15 eligible closed runs** were independently streamed through the unchanged [Node auditor](../../scripts/audit-trace.mjs): 11 real normal `experiment.json` files and four real failed `measurement/summary.json` files. All 15 returned exit 0, **zero errors and zero mismatches**, with empty stderr. This checks identity/accounting counters, monotonic-clock latency and reported rates; it does not validate monitor health, authenticity, capacity or make failed controls valid.

The recount ran sequentially on Node `v24.22.3`, from **2026-12-08 13:57:57.819 to 14:00:57.959 UTC**, with an 8,192 MiB heap cap and 2,000,000-identity bound. Auditor SHA256 is `986dcd44cb3ff2016e702a44d4426111a42aa535e284aaafca17651c13f4678f`. Audited input sizes and mtimes were unchanged afterward. Ordinal 7 is explicitly **cannot recount** because neither a real closed summary nor merged observations exists; its unknown counts are not zeros. Partial ordinal 17 was not audited. Only its file sizes, mtimes and last 256 bytes per role file were inspected; newline-terminated footers do not prove complete capture.

The retained local archive is `artifacts/selected400-interruption-audits-v1/`: the external inventory, original-byte freeze check, per-case audit index, rollup and 15 raw reports/stderr logs. Reports for ordinals 6 and 9 are approximately 20.8 MB and 53.3 MB because they retain unresolved-ID arrays. Public evidence records bounded metadata and counts instead of embedding them. Original role spools, merged traces, telemetry, source snapshots, failures and journals remain undisturbed. No synthetic original study-status file, failure, experiment, watchdog result or cleanup receipt was created.

## Runtime identity versus later analysis

The validated implementation commit is `7bcbd4ee3d6d84d5c2d43ab6e2d8b43e2a3d3556`. Closed runtime certificates record source/lock-tree SHA256 `eb24eba57dcefec4f7b5248d7b0a8ffab5c0bd3b20368157908b376aa87b6c7c`; all 17 created configuration records match that tree, and the JSON retains its 37 component seals. The formal control manifest anchored **115 exact source/config/test/script/infra/lock/CI/operator/guide files** plus the separately frozen prospective protocol. All 115 byte lengths and SHA256s, and the protocol hash, matched **before any post-interruption analyzer repair**. This proves the checked on-disk bytes matched the original manifest at that check, not authenticated prior-import placement or a claim that current postprocessing code executed during the study.

Later offline [analyzer code](../../ctr_platform/analysis.py) has SHA256 `bfe0e924a3c988f220a5d2b21fda27ac1a8a3543d868e9ccae65636ae439eb34`; [study-design code](../../ctr_platform/study_design.py) remains `6c703e1b3c66cabedb30435543791da814f5e58c90b38cd076e8cacd953f8aa3`. The retained local final revised analysis, `artifacts/selected400-interrupted-analysis-v2/analysis.json`, is sealed as `4dbc5857d94bd777fbe24b6338c6aba9b2f034aefa3ab7b8123b141d52d7dfaf`. This is an **analysis revision**, not the source identity of the earlier measured runtime; original snapshots and blobs remain unchanged.

The frozen native runtime was Python 3.12.7, XGBoost 3.4.1, NumPy 2.5.5, scikit-learn 1.9.1, SciPy 1.18.1, confluent-kafka 2.16.2/librdkafka 2.16.0 and psutil 7.2.2. The bound environment SHA256 was `125661bc4cad1eb7c85881dab4f56ccad52003d88f22ccf96fac149ee1b7a58b`. Actual broker readouts recorded Linux cpuset `0-31`, CPU max `200000 100000`, memory max `2147483648`, and the sealed Kafka 4.4.0 image. Native runner CPU/memory/ancestor-job limits remain **unverified/null**, not unlimited. Affinity and saved readouts do not prove idle or exclusive host resources.

## Interruption and bounded failure postmortem

The watchdog started the exact operator at **2026-12-07 23:05:37 UTC**. The last closed journal was ordinal 16 at **2026-12-08 02:27:11 UTC**. Partial ordinal 17's latest resource/role-spool mtimes are around **02:34:03 UTC**. Inspection around **13:49 UTC** found recorded operator PID 36032, source PID 3716, observer PID 5656 and worker PID 47488 absent, and the Docker Linux-engine pipe absent/daemon off. These later observations do not identify the stopping event. **The interruption cause is unknown.** There is no original study status, operator completion, watchdog result or clean-stop/cleanup receipt, and no evidence permitting a clean-shutdown claim.

The watchdog's last progress entry, at 02:33:43 UTC, still labels ordinal 6 active and counts five experiment files; exceptions do not produce normal experiment files. It is stale progress, not the true closure inventory. The 16 original journal records and 20-slot schedule establish the inventory above.

The separate bounded local archive `artifacts/selected400-retention-postmortem-v1.json` examined saved resource rows and small frozen source files, not huge observations or a restarted broker. Among **143,832 valid-commit partition rows**, **zero** recorded `committed < low`. There were 32,237 positive-log-start rows and 552 log-start advances; the preceding recorded commit already exceeded each new low. Therefore observed low-clamping explains **zero direct lag reduction** in those recorded comparisons. Retention overtaking uncommitted input is **not supported by these saved samples** and is not assigned as the failure cause. Non-atomic, approximately 1 Hz snapshots cannot rule out every unobserved transient or other topic/group.

Separate diagnostic candidates remain: failed namespaces skip the normal successful topic-deletion branch; role spools are retained alongside a merged observations stream; capture merge/summary work can continue before monitor/worker teardown; and Python GC/allocation work may merit time-aligned investigation. These are **mechanisms to investigate, not demonstrated causes** of Kafka responsiveness, monitor errors or interruption. Current failed-topic existence is unknown while Docker is off. No post-interruption cleanup was invented or performed, and no offset gap was translated into an asserted list of lost logical IDs.

## Remaining work

Preserve this interrupted generation and diagnose capture/observer failure with time-aligned broker, process and storage evidence. If a **qualified paired gain** is still required, separately declare a fresh, fully controlled confirmation after the failure mechanism and lifecycle controls are addressed; do not selectively rerun favourable cells, extend the old drain, relabel missing inputs, change gates after results or pretend the original 20 cases completed. The next work is measurement/capture/monitor diagnosis and controlled confirmation, **not more ML training or features**.
