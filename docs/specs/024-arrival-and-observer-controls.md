# Spec 024: prospective arrival fidelity and fresh bounded lag observation

Status: specified before implementation. Date: 2026-12-06. Historical traces and their original validity fields are not rewritten.

## Arrival controls

Add a pure `summarize_arrivals` helper and additive `arrival_fidelity` summary. Inputs are measured-phase `(scheduled_ns, sent_ns | None)` pairs, original half-open measurement bounds and the declared constant arrival rate. Existing timing/count populations retain their meaning. Here a start is the existing source initiation timestamp immediately before encoding/enqueue, not broker receipt or physical network transmission.

- **ARR-1:** Report intended/sent/unsent counts, early/out-of-window starts, nearest-rank scheduling-lateness p99, actual interarrival distributions and short-gap fractions. A sub-100-microsecond spacing statistic is descriptive, not a pass/fail floor.
- **ARR-2:** Prospective acceptance requires zero unsent, zero early/out-of-window starts and scheduling-lateness p99 **at most 10 ms**. Intended count must agree with the declared rate and measurement duration; omitted/unknown rate is explicitly unknown and cannot pass the composite claim.
- **ARR-3:** Fixed half-open buckets anchor to measurement start. The 10 ms full-bucket maximum must be at most `ceil(2 * rate * 0.010) + 1`; the 100 ms maximum at most `ceil(1.25 * rate * 0.100) + 1`. At 2,500 starts/s these caps are **51 and 314**. Integer slack handles bucket boundaries, not missing requests. Require at least one complete bucket at each width. Report partial trailing bucket duration/count separately; do not normalize its count by a full window or use it in the peak gate.
- **ARR-4:** Preserve `delivery_accounting_valid` separately from source fidelity. New `claim_valid` requires clean delivery accounting and passing arrival fidelity. Unknown rate or too-short observation cannot masquerade as a valid constant-arrival control. These limits govern this constant-rate source, not future intentionally bursty/Poisson workloads.

The limits were approved before new measurements. They do not change the CTR model, original TTL, 250 ms service deadline, completion boundary or treatment of expiry/late results.

## Lag observer

- **OBS-1:** Replace per-partition fresh watermark RPCs with a committed-offset query and two asynchronous Admin `list_offsets` maps, using `OffsetSpec.earliest()` and `.latest()`. Never use cached highs from an unjoined consumer. The installed client and official API document TopicPartition-keyed futures returning `.offset` values.
- **OBS-2:** One monotonic **2 s total deadline** covers submission and all waits; each request/future gets only the remaining budget. Never restart a 2 s timer for each partition. Validate exact unique matches for all twelve requested topic/partition coordinates, reject per-partition errors, invalid offsets and inconsistent low/high/committed positions. Keep legacy partition lag fields compatible.
- **OBS-3:** Record query start/end/span and completeness. Earliest/latest/committed queries are fresh but not an atomic broker snapshot. Sampling may take longer than one second, so actual timestamps remain authoritative. Do not convert RPC errors or missing partitions into zero lag. Existing monitor-error and completeness gates remain strict; the monitor's 6 s shutdown watchdog remains.
- **OBS-4:** The observer never subscribes/assigns/joins the worker group. A completed sample is all twelve partitions, not a partial success. Error traces survive and invalidate the experiment's resource controls.

## Worker diagnostics wiring

The experiment supervisor passes a fresh `--diagnostics-file` path per worker and retains it in metadata. Worker implementation/CLI propagation is a separate owned increment; no alternate inference or transport implementation belongs here.

After cleanup, inspect every worker's complete JSONL stream with a 1 MiB per-line bound. File existence is not coverage: require the verified actual PID/bundle, contiguous increasing positive batch sequences, at least one nonempty committed batch, outcome/consumed/prediction/callback conservation, and no failed/uncommitted records. Runs longer than one configured second require native producer and consumer records. Explicit nonzero omission counters invalidate complete diagnostic coverage. Malformed, missing, oversized or incomplete evidence produces a named diagnostic error and a false composite claim, never a silent zero. Native client names need not be unique. This gate checks structural coverage, not a promise that every nominal statistics interval was delivered.

Collector poll/decode/log-lock overhead histograms are explicitly deferred; they must not be inferred from worker-local stages or described as already instrumented.

## Acceptance

Tests cover faithful periodic starts, legitimate short gaps, rare 10/100 ms bursts missed by a global lateness percentile, threshold equality, full/partial bucket boundaries, missing/early/outside starts, unknown rate and unchanged delivery accounting. Scripted Admin futures verify exactly two batch queries, complete coordinate matching, fresh offsets, partial/error rejection and a single shrinking timeout budget; no broker throughput is inferred from doubles. Existing observer cleanup/liveness and process-ownership tests remain required.

Reference: [Confluent Python Admin API](https://docs.confluent.io/platform/current/clients/confluent-kafka-python/html/index.html#confluent_kafka.admin.AdminClient.list_offsets).
