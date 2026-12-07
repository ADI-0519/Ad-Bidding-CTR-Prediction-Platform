# Resource observer placement

Resource monitoring is part of the benchmark workload. The optional process mode
moves the existing sampler out of the source interpreter; it does **not** remove
monitoring, add CPU allowances, or change the source, model, worker or SLO gates.
See [Spec 045](specs/045-process-resource-observer.md) for the acceptance contract
and [streaming guide](STREAMING.md) for the wider experiment lifecycle.

## Selecting a mode

The `experiment` command accepts `--resource-monitor-mode thread|process`.
`thread` remains the default and preserves the original same-process sampler.
`process` starts one owned Python-spawned observer process, which instantiates
the **same** sampler and its sampling thread. There is no second lag-reader
implementation.

For an existing experiment invocation, add:

```text
--resource-monitor-mode process
```

Study configuration selects the mode **per case**:

```json
"resource_monitor_mode": "process"
```

Omitting the field selects `thread`; unknown modes fail preflight. The
[diagnostic plan](../configs/kafka-process-monitor-diagnostic.json) and
[long-reference plan](../configs/kafka-process-monitor-reference.json) declare
their other controls explicitly. Changing placement alone is not permission to
transfer results between models, platforms or differently controlled runs.

## CPU budget and ownership

- The observer shares the declared source CPU mask. It does not receive a new
  set of CPUs. The qualifying pilot used source and observer CPUs `8,10,12,14`,
  with workers on the separate declared worker allowance.
- The child records its inherited mask, applies/verifies the requested source
  mask before starting native sampler clients, and reports its actual mask.
  Inheritance evidence is not proof that every earlier interpreter import was
  pinned. Allowed logical CPUs are not exclusive host reservations.
- Source and worker descriptors contain PID and creation time, not live handles.
  The child validates those identities before sampling. The parent verifies the
  actual owned spawn PID, creation time, source hashes and reported placement;
  it does not trust an arbitrary PID supplied in JSON.
- Parent death requests sampler shutdown. Cleanup targets only the owned
  observer; it does not change host clocks, timer resolution, priority or global
  process state.

## Readiness, errors and shutdown

Readiness requires a first **complete, flushed** sample, not merely a live child.
The existing approximately 1 Hz sampling cadence, fresh two-second lag-query
budget and all-partition completeness checks remain unchanged. Resource rows go
to the existing resource file, not through a per-event IPC stream.

There is at most one ready and one final strict JSON-byte status message, each
bounded to 64 KiB. The default startup bound is 30 seconds. Final status follows
sampler shutdown and closed resource output; the parent reads it before joining
the child, then requires a normal zero exit. A final message may legitimately
arrive after the child exits and is checked against its already verified identity.

Recoverable sample errors retain legacy semantics: sampling continues while the
sampler thread is alive. A later complete sample can establish readiness despite
earlier errors, but those errors remain evidence-invalidating. Final error
history is cumulative, replacing—not adding again—the ready snapshot. Bounded
status summaries disclose omitted errors; omissions never imply healthy sampling.

Missing, malformed, oversized or inconsistent status, identity mismatch,
unexpected thread/process death, timeout, sampling errors or forced termination
cannot produce valid monitoring evidence. Shutdown uses an eight-second normal
finish budget, followed if necessary by bounded terminate/join and kill/join
escalation. An unreaped actor raises `FatalResourceObserverCleanupError`:
experiment cleanup still reaps workers and restores parent affinity, but a study
must abort rather than start another case with an unknown surviving observer.
No claim is made that an OS-uninterruptible operation can be cancelled safely.

## Accounting for observer cost

In thread mode, observer work is already included in source-process CPU/RSS;
adding it again would double count. In process mode, resource rows include the
actual separate observer PID, CPU, RSS and thread count, alongside source and
worker samples. Final status also records observer lifetime CPU/RSS. These costs
must remain visible when comparing modes; lower source CPU alone is not a total
system-cost improvement. Lifetime counters include startup and are not
measurement-window CPU averages; sampled RSS is not a measured peak guarantee.

## Current evidence and limits

The source-frozen, real-Kafka 120-second pilot delivered all 300,000 measured
jobs, with 299,980 timely results (99.9933%), conditional p99 68.298 ms, no
monitoring errors, and all declared arrival-fidelity checks passing. It retained
265 complete lag samples. Its verified observer inherited and used the same
four-CPU source mask, exited normally, and reported 7.828125 lifetime CPU seconds
and 134,598,656 bytes RSS. The subsequent
[ten-minute reference and queued follow-up](results/PROCESS_MONITOR_REFERENCE.md)
met their sent-cohort deadline SLO but failed source controls. The pilot alone
is not a sustained-capacity certificate; changing observer placement did not
resolve every input-pacing and capture issue.

The [prior latched-source diagnostic](results/LATCHED_SOURCE_DIAGNOSTIC.md)
motivated placement isolation: source gaps coincided with pre-lag process-stat
work. Moving this work changes interpreter contention, IPC, startup, memory
sharing and scheduling together. It does not independently prove a pure GIL
cause, an idle host, absence of ancestor job limits, or a model-scoring gain.

Ready counters and error summaries are snapshots, not a globally atomic view of
the sampling thread. Strict consistency validation can fail closed if a snapshot
straddles an update; it cannot silently turn an inconsistent snapshot into valid
evidence. Process CPU counters also do not distinguish GIL waiting, blocking I/O
and OS-ready scheduling delays. Neither successful startup nor a clean observer
exit substitutes for delivery accounting, source fidelity, worker diagnostics,
clock assumptions or the declared deadline SLO.
