# Process-monitor pilot: predefined controls passed

**Status: passed pilot, not a final sustained-capacity certificate.** The
predeclared Windows-native run used the original 25-tree bundle, four vectorized
workers, prepared source encoding and split 1 MiB audit buffers. Offered load
was 2,500/s, with 120 s warm-up, 120 s measurement, 15 s drain and the unchanged
250 ms deadline. No new ML fitting or held-out evaluation was performed.

## Pilot outcome

| Measured-cohort quantity | Observation |
|---|---:|
| Scheduled / sent / acknowledged / scored | 300,000 each |
| Timely by original deadline | 299,980 |
| Late scored outcomes | 20 |
| Unsent / expired / unresolved acknowledged outcomes | 0 each |
| Sent-cohort deadline success | 99.9933% |
| Scored-result p99 | 68.298 ms |
| Timely scores observed inside the measurement window | 299,952 |
| In-window timely goodput | 2,499.6/s |
| Source-start lateness p99 | 0.6085 ms |
| Peak starts per 10 ms / 100 ms bucket | 30 / 251 (limits 51 / 314) |

All source checks passed. Delivery accounting, worker diagnostics and monitoring
were valid, with four normal worker exits, zero observer errors and 265 complete
whole-run lag samples. The controller recorded `claim_valid=true` and
`all_evidence_valid=true`. The separate Node recount matched the counters,
latency quantiles and rates over 1,800,000 trace lines; it does not independently
certify epoch precision, monitor health, authenticity or capacity.

The cohort includes bounded-drain observations. In-window timely goodput does
not count drain completions, and is not rounded up to the offered rate. The
reported maximum measured interarrival gap was 3.3859 ms, implying no >4 ms or
>10 ms gaps in that summary population. No new raw-gap scan was performed for
this report.

## Monitoring coverage and visible cost

Inside the half-open 120 s measurement window, **119 samples** were complete
with all 12 partitions. Across their 118 start-to-start intervals, median cadence
was **1.0065651 s** and maximum gap **1.0234933 s**. The first measured sample
started 0.7941739 s after the boundary; the last started 0.0886105 s before the
end. Neighboring samples bracketed the window at -0.2131146 s and +0.9186413 s.
These are sampled observations, not continuous monitoring or a new acceptance
threshold.

The observer's inherited, requested and final affinity was `[8,10,12,14]`, the
same four-logical-CPU source allowance; no additional CPU budget was granted.
Startup affinity observations do not certify every earlier import/thread.
Across the measured sample endpoints (119.1172 s), the separate observer used
**3.3125 process-CPU seconds**, approximately **0.02781 cores**, with peak RSS
**134,823,936 bytes**. The source used approximately **0.53755 cores** and reached
1,600,000,000 bytes RSS, including bounded audit state. Process CPU includes all
threads, Windows accounting is coarse, and RSS can double-count shared pages.
The observer's final lifecycle CPU counter was 7.828125 s; it is not added to the
source counter or mistaken for measurement-only CPU.

The process/self-stat span before the lag query still had median **24.5965 ms**
and maximum **48.7344 ms**, but ran in the separate observer. Lag-query median
was 2.7682 ms. The observer terminated cleanly; its workload and memory were not
hidden by moving them outside the source process.

## Scope and retained evidence

This is a prospective **observer-placement/lifecycle intervention** under
[Spec 045](../specs/045-process-resource-observer.md), including a first-complete-
sample startup wait and an additional observer self-snapshot. It is not a pure
GIL experiment or a quantified causal speedup. The host was non-exclusive; no
host-clock, priority, deadline or gate change was used. The source/config/model
were frozen for the run.

The [computed JSON](process-monitor-pilot.json) records the exact small-input
seals, upstream recount, source-tree identity, coverage and observer cost. Large
raw traces remain local. Their size is recorded, but a new full raw hash is
explicitly deferred while the separate ten-minute reference runs; no large
trace was read or rehashed to prepare this report. That reference's outcome is
not included or assumed here. No HTTP, SQL-sink, production or maximum-capacity
claim follows from this one Kafka-output pilot.
