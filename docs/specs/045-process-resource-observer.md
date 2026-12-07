# Spec 045: optional owned process for the existing resource sampler

Status: implemented after observed missing-module and six lifecycle-regression
red phases. All 22 standalone pytest cases passed, including actual standard
Windows spawning with an explicitly labelled fake control sampler. Independent
review found no remaining lifecycle blocker. Real shared-sampler/Kafka execution
and comparative performance evidence remain separate checks. Specification and
lifecycle acceptance tests preceded implementation.

Pinned Windows psutil process/thread-count queries retain the interpreter GIL.
Closed-run attribution places every >10 ms source gap and bad burst bucket in
the pre-lag process-stat spans, which cover a small portion of measurement. This
motivates one controlled observer-placement change, not disabling monitoring or
assuming every Kafka/OS call retains the GIL.

## Interface and ownership

The import-safe `resource_observer` module exports `RESOURCE_MONITOR_MODES`,
`validate_resource_monitor_mode`, frozen `ProcessIdentity(pid,created_at)` and
`ProcessResourceMonitor(path,bootstrap,group,topic,worker_identities,source_identity,
*,source_mask,ready_timeout_s=30,finish_timeout_s=8)`. Existing thread mode remains
the default, unchanged. Process mode provides `start`, `finish`, `errors`,
`sample_count`, `complete_lag_samples` and metadata for the existing orchestrator.
Root separately owns experiment/CLI/study/analysis integration.

- OBS-1: Use `multiprocessing.get_context("spawn")` with one owned child, bounded
  stop Event and one-way JSON-byte status Pipe. Never pickle live psutil, Kafka,
  file or process handles into configuration. All process identities contain
  only validated PID/creation time; child verifies source/workers before querying.
- OBS-2: Source must already have its declared mask before spawning. Child
  confirms/applies the same or narrower inherited source mask before lazily
  importing the existing sampler/native clients. It grants no extra CPU budget.
  Standard Python Windows venv spawning owns the actual PID; do not add custom
  redirector/environment tricks. Capture and validate actual child PID/creation
  time, affinity and source hashes, rather than trusting supplied JSON alone.
- OBS-3: Lazily instantiate the **existing `_ResourceMonitor`**, including its
  existing thread, and reuse all sampling/lag/error/close work. Do not implement
  another lag reader. The child watches the stop Event and its actual MP parent;
  parent death triggers stop, not indefinite intended background sampling.
  OS-uninterruptible calls still have OS termination limitations.
- OBS-4: Ready means a first complete flushed sample exists. At most one ready
  and one final status are sent; startup failure can send a final failure without
  ready. Final follows sampler finish/join/closed output. Preserve complete/error
  counts, bounded error summaries and explicit omission counts; omissions or
  missing status never imply healthy monitoring. Full sample rows remain in the
  original resource file. Root adds actual observer PID/CPU/RSS to those rows so
  moving CPU/memory into another process does not hide its cost.
- OBS-5: Encode finite strict JSON bytes, maximum 64 KiB per message; receive with
  that explicit limit. Validate schema, identity, source hashes and nonnegative
  integer counters. Source/worker identity, endpoint, mask, 1 Hz cadence, fresh
  two-second lag budget and 12-partition completeness semantics are unchanged.
  The separate observer shares the source allowance, not exclusive host cores.
- OBS-6: Parent start and finish are finite. Read final status **before joining**
  to avoid a full Pipe blocking child exit. Require clean sampler final status,
  actual zero child exit and complete evidence, not merely a startup message.
  Timeout/EOF/malformed/oversized/identity mismatch/death must propagate failure.
  Stop and reap only the owned child: graceful Event, bounded join, terminate,
  bounded join, kill/join escalation. Never global process-tree termination or
  deletion of evidence. A forced stop cannot produce valid observer evidence.

The new mode changes monitoring placement, IPC/control work and memory sharing;
any observed improvement is a declared architecture treatment, not proof of a
pure GIL effect, model optimisation or idle host. Same-PID thread-mode process
cost must not be added twice; process-mode observer cost is a distinct process.
No payload, source pacer, model, worker, host clock/priority or acceptance gate is
changed. Unknown historical modes remain descriptive rather than fabricated.

Acceptance checks strict mode/identity/JSON bounds, actual PID/source-hash trust,
ready/final sequencing, final-before-join, failures/nonzero exits, timeout and
owned cleanup using deterministic process/connection doubles. Child lifecycle
tests reuse a tiny fake sampler solely for control semantics; they are not lag or
performance evidence. Root separately runs the real existing sampler against
Kafka, followed only then by newly declared matched profiling/serving cases.
