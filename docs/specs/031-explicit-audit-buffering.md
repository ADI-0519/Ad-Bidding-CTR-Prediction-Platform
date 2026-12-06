# Spec 031: explicit binary audit-file buffers

Status: implemented after spec-first red/green validation. Focused capture tests passed; full-suite and prospective diagnostic validation remain separate gates. Date: 2026-12-06.

## Evidence and hypothesis

The queued v4 diagnostic failed during warm-up at its fixed 8,192-record cap, not its 8 MiB pending-byte cap. All accepted frames were subsequently written, but two rejections made capture invalid. Long background buffered-write wall spans and queue residence motivate testing raw-write/flush frequency; they do not prove filesystem service time, GIL starvation or any one host cause.

Python documents that BufferedWriter flushes when its buffer fills or closes and that potentially blocking file I/O releases/reacquires the GIL. Its unspecified default buffering is device-dependent. Therefore v4 remains a **historical implicit-default** run, not retrospectively certified as an explicit 8 KiB baseline.

## Narrow intervention

- **BUF-1:** Export one pure `validate_audit_buffer_bytes(value) -> int`. Accept builtin integers from 4,096 through 1,048,576 inclusive; reject booleans, floats, strings, missing values and out-of-range sizes before creating files or starting an actor.
- **BUF-2:** Add `AuditTrace(..., buffer_bytes=8192)`. Every capture stream uses exclusive binary `open("xb", buffering=buffer_bytes)` through the existing shared stream-opening path. No separate queued serializer, alternate scoring or new write batching.
- **BUF-3:** Report `per_stream_buffer_bytes`, `number_streams`, and `maximum_total_buffer_bytes`. Shared mode has one stream; split/queued modes have two. Two 1 MiB role buffers are an explicit **2 MiB non-queue allowance**, additional to pending serialized frames, foreground temporary frames and bounded container overhead. This is capacity accounting, not a promise of exact total process RSS.
- **BUF-4:** Preserve the 8 MiB pending payload limit including in-flight, 8,192-record cap, 2 MiB frame cap, ten-second actor drain, sticky rejection/failure handling and fatal unjoinable-writer behavior. Keep serializer, pacing, deadlines, model and Kafka settings unchanged. Do not enlarge the queue or also add dequeue batching.
- **BUF-5:** Close/merge and byte-count checks still seal capture. Buffered acceptance is not fsync durability; no power-loss guarantee is added. The untimed merger is not the buffer experiment's timed component.

## Acceptance and prospective diagnostic

Before implementation, tests must fail because the argument/validator and explicit open policy are absent. Verify exact buffering passed for each capture stream, identical fully closed raw bytes across 8 KiB/1 MiB settings, correct one/two-stream capacity metadata, and rejection before partial generation. Existing overflow, I/O failure and fatal-cleanup tests remain required.

The next queued candidate uses an explicit 1 MiB size with unchanged 120 s warm-up /120 s measurement /15 s result drain at 2,500/s and the same resource controls. Retain the failed v4 evidence. Require complete no-rejection capture, exact recount, trustworthy monitoring and unchanged source-fidelity/SLO gates. A single successful follow-up would be a sequential diagnostic, not a causal speedup certificate; matched repetitions remain separate work.

Sources: [Python binary buffering policy](https://docs.python.org/3.12/library/functions.html#open), [BufferedWriter flush behavior](https://docs.python.org/3.12/library/io.html#io.BufferedWriter), [GIL and file I/O](https://docs.python.org/3.12/c-api/init.html#thread-state-and-the-global-interpreter-lock).
