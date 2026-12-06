# Spec 017: bounded source-process GC pause diagnostics

Status: specified. This is a diagnostic increment, not a changed capacity-validity rule.

- **GC-1:** A small `GCPauseTrace` context records start/stop monotonic timestamps, generation, duration and collected/uncollectable counts from Python `gc.callbacks`. Its default diagnostic mode does not disable/enable collection or alter thresholds. The worker processes are untouched. [Spec 019](019-bounded-source-gc-policy.md) separately extends it with an explicitly selected bounded driver policy.
- **GC-2:** Bound retained intervals (default 10,000), retain total count/duration/max and dropped-interval count, and perform no filesystem logging inside callbacks. Restore the callback list by removing only the helper's callback, including exception paths; do not remove unrelated callbacks.
- **GC-3:** Observe the source/collector process during its timed warm-up, measurement and drain. Append retained pause intervals to the existing raw trace only after the timed drain ends. Put aggregate diagnostics in the summary. Both collector and source share the same process GC policy and monotonic clock.
- **GC-4:** Diagnose correlation with source scheduling gaps using raw intervals. Overlapping GC callback intervals support a cause hypothesis; they do not measure native inference or prove that every pause is due to GC. Collection remains enabled in this increment.

Acceptance forces explicit collections in a deterministic small context, checks nonnegative captured durations, retention bounds, unchanged GC enablement and callback restoration after normal and exceptional exit. Existing scheduling, phase-end misses, validity gates, deadlines and throughput boundaries remain unchanged.
