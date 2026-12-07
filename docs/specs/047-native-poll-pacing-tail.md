# Spec 047: optional native-poll tail for absolute source pacing

Status: specified with deterministic acceptance tests before implementation. Date: 2026-12-07.

## Evidence and scope

The queued capture diagnostic retained one missed final source occurrence while all other source checks passed. The preceding closed long run likewise missed its last occurrence, scheduled 400 microseconds before phase end. Its preceding send started only 65.8 microseconds before that final target. The unsent record does not contain a rejection timestamp or sleep trace, so oversleep, preemption and preceding work remain possible explanations. A separate small Windows primitive diagnostic observed approximately 0.5 ms sleeps for 0.2/0.4 ms requests; this is not a hard latency bound or a causal pipeline experiment.

This increment tunes source waiting explicitly. It changes no model/worker, Kafka durability, clock domain, intended schedule/count, phase boundary, admission denominator or acceptance gate. Zero unsent remains mandatory. No global timer-resolution, affinity, clock or priority mutation is introduced.

## Contract

- **TAIL-1:** Export `validate_source_poll_tail_ns(value) -> int`, accepting only builtin integers from 0 through 1,000,000 inclusive. Reject booleans, floats, strings, missing values and out-of-range values. Public `run_benchmark(..., source_poll_tail_ns=0)` validates this configuration before transport/filesystem side effects and records the actual value explicitly.
- **TAIL-2:** `_wait_until(..., poll_tail_ns=0)` retains its existing absolute-target clock, poll, sleep and cancellation behavior at zero. Keep default call-mock compatibility: the source passes no additional pacer keyword for the zero/default path.
- **TAIL-3:** With a positive tail, require a producer even if the target is already due; never silently substitute a GIL-holding Python-only spin. Keep nonblocking `producer.poll(0)` service and recheck the original target/stop state. Above the tail, sleep for at most `remaining - tail` and the existing 10 ms sleep chunk. Inside it, poll/recheck without an explicit sleep. Do not return before the target, rebase a late target, reset TTLs, shift phase end, or count work in the drain as in-window throughput. Cancellation inside a callback wins even if that callback crosses the target.
- **TAIL-4:** The value is a **tail-entry threshold, not a hard runtime/cancellation bound**. Native poll releases the GIL around native work, but invokes real callbacks that can reacquire it, do capture work or overrun. OS preemption is also unbounded by this setting. At 2,500 scheduled starts/s the 400 microsecond period is smaller than a 500 microsecond candidate tail, so polling may occupy most interarrival intervals. Measure and charge its CPU cost within the existing source allowance; do not call it a cheap occasional spin.
- **PLAN-1:** Study cases default `source_poll_tail_ns` to 0 and freeze/forward the effective value. Analysis requires explicitly recorded actual metadata to match each case's validated value; boolean/float/out-of-range values are invalid even if identical. Declared tail differences are legitimate treatments, not cross-pair equality failures. Historical missing actual values remain unknown/descriptive, not retrospectively inferred.

## Acceptance and prospective execution

[Pacer tests](../../tests/test_benchmark.py) use exact fake clocks and callback-driven progress: verify the zero-tail legacy call sequence, sleep-before-tail/no-sleep-inside behavior, no early return, oversleep without rebasing, callback overrun without added waits, callback cancellation priority, strict bounds and positive-tail refusal without a producer. Lifecycle tests verify entry validation before transport/output, explicit configuration propagation and unchanged original deadlines/counts. No performance timing threshold belongs in these tests.

Before any new pipeline claim, run a separate unprofiled native calibration of the declared candidate (initially 500,000 ns) against zero, recording achieved cadence, failures, native polling work and whole-role/process CPU. Preserve all outcomes. A later newly declared pilot still needs unchanged source, accounting, monitoring and SLO gates; the configured tail cannot guarantee zero misses or hard real-time behavior.

Source: pinned [confluent-kafka producer polling implementation](https://raw.githubusercontent.com/confluentinc/confluent-kafka-python/v2.16.2/src/confluent_kafka/src/Producer.c). Its native call-state bracketing motivates the polling choice, not a promise about callback duration.
