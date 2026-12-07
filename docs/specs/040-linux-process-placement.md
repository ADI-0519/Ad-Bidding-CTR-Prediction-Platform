# Spec 040: Linux pre-import placement and captured broker provenance

This is a bounded reference-deployment control. It does not change pacing,
prediction, TTL, queue, accounting or validity thresholds.

- PLACE-1: Generic callers remain restricted to their original process affinity.
  Only Linux with explicit `CTR_REFERENCE_CPU_IDS` may declare a larger reference
  CPU budget. Parse distinct bounded CPU IDs/ranges, verify the declaration is
  contained in `/sys/fs/cgroup/cpuset.cpus.effective`, and require the original
  parent mask and all requested masks to remain inside that declaration. Missing
  or inconsistent kernel evidence fails before topics/process creation. Windows
  ignores this Linux-specific opt-in and preserves its current behaviour.
- PLACE-2: Launch Linux workers through `taskset --cpu-list <effective worker
  mask> <python> ...` before Python/native-library imports. Keep the existing
  native thread environment values at 1. Fail if taskset is unavailable. Source
  reference entrypoint pinning before Python import is configured by the image;
  do not retroactively claim it from setting only the main thread later.
- PLACE-3: At readiness, obtain bounded stable snapshots of every live Linux TID
  for source and verified actual workers. Each observed TID's affinity must equal
  its requested/effective mask, or fail before measurement. A disappearing TID
  may trigger a bounded retry, never omission from a claimed complete snapshot.
  Record actual masks/TIDs. Later source/observer/native threads inherit their
  creating thread's mask; the snapshot is not a continuous exclusivity guarantee.
- BROKER-1: Optional `broker_environment_path` in experiment/study configuration
  supplies actual independently captured JSON. Require version 1, exact matching
  bootstrap string, pinned image SHA256, nonempty resolved Compose object and
  broker/runner resource objects containing actual cgroup `cpuset_cpus`,
  `cpu_max` and `memory_max` strings. Validate finite quota/memory values or explicit
  kernel `max`, preserving all original inspect/config fields and raw-byte hash.
  This reader records provenance; it does not authenticate Docker or invent
  resource observations. Missing optional evidence remains explicitly null.
- BROKER-2: Expose `experiment.broker_environment_sha256` and full evidence; pass
  the same configured path through repeated studies and the experiment CLI.
  Reject malformed/endpoint-mismatched evidence before side effects. A file
  changing during a run prevents valid evidence; do not silently recapture it.
  Studies anchor the initial raw-byte hash in their plan and check it before each
  run and against returned experiment metadata. Replaced/missing evidence is a
  failed scheduled case, never a silently re-frozen control.

Acceptance tests mock Linux kernel boundaries explicitly, so Windows CI does not
pretend to inspect a cgroup mount. They cover opt-in budget widening, unsafe masks,
pre-import command ordering, every-TID mismatch/instability, native environment,
source restoration, broker JSON/hash/endpoint/resource guards and study/CLI
propagation. Actual reference-container preflight is separate runtime evidence.
