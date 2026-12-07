# Spec 037: share the existing explicit-sleep absolute pacer

Status: implemented after observed preimplementation failures for the optional
producer and component-reuse contracts. Independent backward-compatibility review
found no blocker; focused execution and prospective timed results are recorded
separately. The specification and acceptance tests preceded the narrow change.

The completed first capture-component matrix preserved every admitted frame but
failed physical arrival-fidelity gates. Both lightly utilized paced roles had
roughly 15 ms scheduling tails. After that matrix, a separate 100-sample-per-case
primitive diagnosis on the same runtime observed:

| Requested delay | Event.wait p50 / p99 | time.sleep p50 / p99 |
|---|---:|---:|
| 0.2 ms | 15.5067 / 16.0038 ms | 0.4989 / 0.5815 ms |
| 0.4 ms | 15.5007 / 15.8569 ms | 0.4982 / 0.7156 ms |

This supports correcting the component's duplicate Event.wait pacing path. It
does not prove that timers caused every previous source stall, that I/O/GIL are
irrelevant, or that high-resolution sleeps guarantee a capacity/SLO pass. Retain
the original matrix and timer diagnosis unchanged; prospective runs receive a
different source fingerprint. No historical validity field is rewritten.

## Minimal shared contract

- PACE-1: Extend the existing `benchmark._wait_until` signature to optional
  `producer=None`. Preserve its absolute target, stop checks, injectable clock
  and sleep, positive sleeps of at most 10 ms, and return contract. Do not spin,
  adjust system timer resolution, move the target, or reset a deadline.
- PACE-2: When a producer is supplied, preserve the existing `poll(0)` callback
  servicing and ordering. When absent, skip only that optional poll. Do not
  create a no-op producer or another pacing implementation.
- PACE-3: The capture component calls that same helper for every physical-frame
  target and for its final phase-end wait. Events remain appropriate for untimed
  readiness/start/cancellation and bounded thread joins; those are unchanged.
- PACE-4: Keep all workload counts, physical 2r/r rates, half-open phase boundaries,
  TTLs, queue limits, audit serializer/writers/buffers, GC and profiler policies
  unchanged. A shorter sleep is not permission to initiate outside the phase.

Acceptance uses deterministic fake clock/sleep callbacks: an early-returning
sleep cannot cause an early target return; supplied producer polling remains
nonblocking; cancellation is observed between bounded sleeps. A tiny component
fixture verifies reuse for frame targets and the end boundary, without asserting
real microsecond timing in a unit test. Full-suite and fresh timed runs are
separate checks. Profiled runs remain diagnostic-only.

Primary implementation references:
[Event/Condition wait](https://github.com/python/cpython/blob/v3.12.7/Lib/threading.py),
[Windows timed-lock rounding](https://github.com/python/cpython/blob/v3.12.7/Python/thread_nt.h),
[Windows wait resolution](https://learn.microsoft.com/en-us/windows/win32/sync/wait-functions#wait-functions-and-time-out-intervals),
[Python sleep implementation](https://docs.python.org/3.12/library/time.html#time.sleep).
