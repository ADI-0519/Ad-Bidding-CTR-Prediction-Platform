# Spec 027: source/collector audit-writer isolation

Status: specified before implementation. Date: 2026-12-06.

## Question and intervention

The instrumented v2 diagnostic served every emitted measured job within its deadline, but its source failed the prospective fidelity gate: one final-slot miss, p99 lateness 13.0135 ms and compressed catch-up bursts. Existing timestamps do not identify whether logging, scheduling, callback work or the GIL caused the source stalls. Do not label a shared trace lock as proven root cause.

Compare exactly one intervention: **thread-owned files/locks instead of a shared file/lock**, inside the same source/collector process. Keep model, workers, source CPU mask, producer settings, clocks, sleep/pacing, GC policy, original TTL and measurement boundary unchanged. The tiny final-slot miss is a separate phenomenon; this increment must not move the last scheduled start or extend the send phase.

## Contracts

- **MODE-1:** `trace_io.AUDIT_WRITER_MODES = ("shared", "split")`; one pure `validate_writer_mode(value) -> str` validates the option. `run_benchmark(..., audit_writer_mode="shared")` preserves the default shared behavior. Callers validate before side effects; there is no second mode-choice implementation.
- **WRITE-1:** One serializer/writer path handles every original `kind` and payload. Shared mode gives source/ACK and collector roles the same buffered file and lock. Split mode gives each role a dedicated buffered file and lock. A role has exactly one writing thread; cross-role collector I/O must not acquire the source lock in split mode. No queues, discarded audit rows, per-record model reload or alternate scoring paths.
- **TRACE-1:** Shared capture writes `observations.jsonl`. Split capture retains `source-observations.jsonl` and `collector-observations.jsonl`, then a single helper concatenates them into an exclusively created `observations.jsonl` only after capture/drain/collector join. Every captured row and timestamp is preserved. Concatenation is deterministic source-then-collector, **not chronological file order**; semantic auditors must use the recorded timestamps/identities. Preserve spools on failure; never overwrite earlier evidence.
- **PROBE-1:** Both modes measure per-role lock acquisition, serialization/formatting and buffered write spans using local monotonic time. Keep only count, total, maximum and at most eight largest intervals per stage. No extra unbounded per-record timing history. Acquire/probe/serialize/write logic is shared; statistics bookkeeping happens after lock release. These wall spans include scheduling/GIL effects, may overlap across roles, exclude bookkeeping, and are neither CPU time nor fsync/disk-latency certificates.
- **LIFE-1:** Close all streams, retain visible formatting/write/close/merge failures, and publish capture completeness. A swallowed collector-thread I/O error cannot result in complete/valid capture. Failed split capture leaves its spools and does not fabricate a complete merged trace. Close/merge/metadata costs are recorded separately after the timed source/drain; split mode adds explicit untimed copying I/O.
- **AUDIT-1:** Future `delivery_accounting_valid` means clean accounting of sent/acknowledged work; unsent scheduled work belongs to arrival fidelity instead. New composite `claim_valid` still requires zero unsent through the unchanged arrival gate. The historical v2 field included zero-unsent and remains preserved, not retroactively rewritten.

## Diagnostic comparison and acceptance

Use the same predeclared 120 s warm-up / 120 s measurement / 15 s drain at 2,500/s with fixed four-worker/model/CPU controls, recording writer mode in configuration. Preserve both outcomes regardless of pass. Compare source fidelity and source/collector acquisition/format/write spans, not just achieved prediction rate. If split mode does not improve the source gaps while measured writer spans are small, reject this hypothesis; do not also tune sleep or loosen the gate.

Unit acceptance covers both modes retaining identical record contents, exclusive output refusal, bounded timing history, actual two-thread capture, invalid mode refusal, visible I/O/format failure and preserved failed spools. Benchmark lifecycle doubles must retain identical accounting/timestamps and show unsent work fails fidelity without being mislabeled as an acknowledged-delivery failure. Unit timings are not performance evidence.
