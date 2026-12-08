# Spec 054: sampled runtime placement continuity

Status: implemented after a spec-first RED phase (11 failures, one pass) and
focused GREEN validation (100 tests and 113 subtests). No benchmark or historical
placement result is implied; independent review and wider integration checks
remain separate gates.

## Contract

- For an explicitly requested source or shared-worker CPU mask, pass the already
  verified startup observations to the existing resource sampler as expectations.
  Thread and process modes use the same sampler. Source and worker expectations
  are independent; an unspecified mask (`None`) retains historical semantics and
  must not acquire an invented placement guarantee.
- On each existing 1 Hz resource row, read `cpu_affinity()` for each process with
  an expectation. Preserve its observed `cpu_affinity`, `expected_cpu_affinity`
  and `affinity_matches_expected` beside the existing PID/CPU/RSS/thread fields.
  Compare sets, not list order. The separate process observer also samples its
  own affinity against its verified startup observation, without extra process
  discovery or a second sampling loop.
- A mismatch or unreadable affinity records a row-local `placement_mismatches`
  error and a sticky monitor error. Preserve known resource and lag observations
  and continue collecting where possible. Later recovery does not clear the
  error. In thread mode, the existing experiment evidence gate returns an invalid
  final claim. In process mode, an erroneous terminal observer status remains a
  failure: preserve `failure.json`, raise after owned cleanup, and do not turn an
  exited/error observer into a successful experiment. The existing strict study
  policy stops subsequent cells in either case. Preserve original error/cleanup
  precedence. No validity, lag completeness, cadence, deadline or CPU-budget gate
  is relaxed.
- Runtime checking never sets affinity, repins an actor, expands an allowance,
  retries a failed cell, or attributes a reset to an unidentified actor. Existing
  startup placement and normal owned cleanup/affinity restoration remain intact.
- Carry only bounded immutable-value mask copies through the existing spawn
  configuration. Preserve PID/creation-time identity checks, bounded status IPC,
  source hashes, ownership, finite shutdown and observer cost accounting.

## Scope and limits

This is sampled process-affinity continuity, not continuous OS enforcement,
exclusive-core reservation, quota certification or a new per-thread snapshot.
Changes between samples, unsampled threads and historical runs remain unknown.
The motivating short owned-process observations do not identify who changed a
mask and cannot certify an eight-CPU reference budget from the agent context.
Long benchmark work remains separately blocked until the runtime is established.

## Acceptance

Small fake-process tests first fail for an explicit source/worker/observer
mask drifting after startup; they then verify observed and expected masks,
sticky invalidity after recovery, continued resource/lag rows, getter failure,
no runtime setter, independent optional source/worker expectations and unchanged
unrequested-mask behavior. Both experiment wiring modes must transport verified
startup values rather than a fresh unverified baseline. Existing real-spawn and
resource/lifecycle tests remain green, including the real-spawn lifecycle fixture.
Ruff lint/format and whitespace checks pass. No Docker, load run or model training
is needed for these checks, and none is authorized by this change.
