# Spec 013: local Kafka experiment orchestration

Status: specified; measurements and real-process evidence are recorded separately. Date: 2026-12-06.

## Scope

`run_experiment` provisions fresh 12-partition development topics, launches independently loaded Python worker processes, waits for a stable complete consumer group, runs the real source/collector benchmark, records resource evidence, and gracefully stops only its own workers. It does not provision containers, change broker configuration, infer CPU topology from logical IDs, or turn an exploratory run into sustained-capacity evidence.

## Contract

- **PRE-1:** Validate positive worker count (at most 12), batch settings, benchmark limits, source/bundle paths and optional CPU masks before launching processes or provisioning topics. CPU IDs must be distinct nonnegative integers available to the current process. Refuse reuse of an existing experiment output directory.
- **LIFE-1:** Use a fresh topic namespace/group per run. Launch workers via the selected `sys.executable`, without a shell, with OMP/MKL/OPENBLAS thread counts set to one. Retain commands, PIDs, stdout/stderr logs, readiness files and final exit codes.
- **READY-1:** Begin publication only after all workers have assigned readiness markers and the broker reports the group STABLE with exactly the requested member count. Fail readiness within 30 seconds; a worker exit is an explicit failure.
- **CPU-1:** Optional worker IDs are one shared logical-CPU mask applied to every worker, not extra cores per worker. Optional source affinity applies to the parent source/collector process. Validate both masks against the original available set and restore the parent's affinity in `finally`, including failures. Record requested and observed masks and platform limitations.
- **PID-1:** A Windows virtual-environment executable can be a redirector: the launched PID need not execute inference. After group readiness and before source publication, validate each readiness file's PID, bundle hash and initial assignment. The actual PID must equal the launcher or have the captured launcher PID and creation time in its parent chain. Never pin, monitor or terminate an unrelated PID supplied by file contents. Pin and verify the actual worker; retain both launcher and actual identities. Monitor the actual process, and track its verified handle independently for cleanup even if its launcher exits. Readiness assignments are initial snapshots, not replacements for the broker's final stable group assignment.
- **MON-1:** A separate monitor samples approximately once per second: parent and worker RSS, cumulative user+system CPU seconds, process/thread counts, and per-partition committed input lag. The lag observer never subscribes/joins the worker group. Network requests have short finite bounds. Persist actual sample timestamps and monitor errors; sampling is not guaranteed to be exactly periodic. Count complete lag samples separately; combined evidence requires at least one sample covering all 12 partitions without an error.
- **STOP-1:** On success or failure, stop monitoring, create a graceful worker stop marker, and allow a shared 10-second worker shutdown budget. Only tracked child processes still alive after grace may be terminated/killed, with bounded waits. Never leave a partial-launch worker running. Close logs and restore parent affinity regardless of exceptions. A log-close error is retained as cleanup failure and cannot skip other log closures or parent-affinity restoration.
- **EVID-1:** Preserve the benchmark's raw measurement directory and write an experiment summary with source/config/runtime versions, source-tree hash, topology notes, effective affinities, process exits and monitor errors. A failed setup/run leaves a failure artifact and raises; missing resource evidence or abnormal exits invalidate the combined experiment claim. Raw timings and counters remain available for diagnosis.

The worker's optional `stop_file` is checked no more than ten times per second using a monotonic interval; its existence requests graceful completion of the current batch. Filesystem checks must not add one stat call per batch in a batch-size-one throughput run.

## Acceptance

Use controlled process/client doubles only for lifecycle and validation—not performance. Cover invalid CPU masks before side effects, partial-launch cleanup, benchmark failure cleanup, affinity restoration, stable-group readiness and shutdown escalation. Real-broker runs must additionally establish separate worker PIDs, stable membership, unchanged member count while lag monitoring, final zero exits and useful resource traces before any throughput claim.
