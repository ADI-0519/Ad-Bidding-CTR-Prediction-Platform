# Spec 046: truthful native-runner environment evidence

Status: proposed while the predeclared long reference is running. Documentation
only: no implementation, environment capture or changes to that run are implied.
Implementation and tests must wait until the reference closes.

## Problem and scope

[Format 1](040-linux-process-placement.md) records actual broker and runner
cgroup resource strings. A native Windows source/collector and workers do not
have those Linux-runner observations. Do not invent a runner cgroup, equate CPU
affinity with a quota, or describe uninspected Windows/ancestor job constraints
as unlimited. Add a narrowly tagged format 2 for this deployment instead.

Keep format 1 parsing and meaning unchanged. Keep payloads, models, native
inference threads, observer work, clocks, pacing, phases, accounting and all
acceptance gates unchanged. This is provenance validation, not an authenticator,
a host-idleness test or a new performance result.

## Proposed format 2

Retain `format_version`, exact `bootstrap_servers`, actual pinned `image_digest`,
nonempty resolved `compose_configuration`, and preserved original capture fields.
Require `format_version=2` and these two resource variants:

- `resources.broker.kind="cgroup_v2"`: retain actual `cpuset_cpus`, `cpu_max` and
  `memory_max` strings read from the broker, with their existing bounded syntax.
  A kernel `max` is valid only when actually observed. Keep the captured inspect
  and resolved Compose values; do not substitute requested limits for readouts.
- `resources.runner.kind="native_host_affinity"`: require explicit declared
  `source_cpu_ids` and `worker_cpu_ids`; `cpu_max=null`, `memory_max=null`, and
  `limits_status="unverified"`. Non-null invented quota/memory limits are invalid
  for this variant. Null means unknown, **not unlimited**.
- `resources.runner.host`: capture `platform`, `processor`, `logical_cpus`,
  `physical_cpus_reported` and `ram_bytes` from actual runtime observations.
  Logical CPU count and RAM bytes must be positive integers, never booleans.
  Physical CPU count may be explicitly unknown; processor text can remain
  unknown as reported. Neither field establishes exclusive physical cores or
  unique machine identity. Preserve unknowns rather than filling guessed values.

Each source/worker mask contains distinct bounded nonnegative IDs and must fit the
observed host CPU range and existing available-affinity guard. Every worker
shares the declared worker mask: its size is not multiplied by worker count.
Masks can document allowances but cannot establish exclusive reservations.

Broker cpuset IDs are in the Docker Linux-guest namespace; native runner IDs are
Windows-host logical processor IDs. Do not compare those numbers to claim
cross-host/guest disjointness or add them into a dedicated physical-core budget.

## Per-experiment binding

- ENV-1: Validate schema, endpoint, actual runtime host fields and requested
  source/worker masks before topics or child processes are created. Reuse the
  existing mask and resource validators rather than adding another grammar.
  Reject mismatches; do not quietly update the ledger from the new run.
- ENV-2: Before the source clock starts, bind the ledger to the existing verified
  source affinity and every verified actual worker affinity. Reuse readiness
  observations; do not add native process queries to the timed source loop.
  A process observer must remain inside the source allowance and retain its
  existing verified affinity/status/cost evidence. Thread observer cost remains
  included in the source process, not an additional process to count twice.
- ENV-3: Capture one real ledger before the first paired case. Freeze its exact
  raw-byte SHA256 in the study plan and retain existing checks before each case,
  against returned metadata, and after execution. Missing/replaced/changed
  evidence is a failed control, never a silently recaptured environment.
- ENV-4: Preserve the full evidence and actual runtime metadata. Existing
  [comparison guards](039-study-environment-controls.md) still require matching
  model/data/code/runtime/partition/environment identities and each case's own
  declared controls. Scalar/vectorized and worker-count treatments may differ
  only as predeclared; observer/source encoding/audit choices stay fixed unless
  explicitly made separate treatments.

The earlier reference and historical runs keep their original metadata. Do not
insert a new fingerprint retroactively or infer missing historical controls.
The long reference and later paired study answer different questions; a valid
reference alone is not an optimisation speedup or maximum-capacity estimate.

## Acceptance before subsequent execution

Tests should establish unchanged format-1 support; truthful format-2 native
unknown limits; rejection of wrong variants, fabricated limits, malformed/bool
host or mask fields; host/runtime/requested-mask mismatches before side effects;
actual-readiness-mask mismatches before publication; and unchanged frozen-hash
replacement guards. Retain finite historical metrics without inventing comparison
eligibility. No timing threshold or required positive speedup belongs in tests.

After tests and source freeze, capture actual evidence and run the separately
declared paired study. Do not pool earlier failed, differently controlled or
environment-unbound runs into a favourable causal comparison.
