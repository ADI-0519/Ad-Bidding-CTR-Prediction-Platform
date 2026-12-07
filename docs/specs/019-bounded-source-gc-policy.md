# Spec 019: bounded source-audit cyclic-GC policy

Status: specified. This is benchmark-driver tuning, not a model or worker optimization.

The preserved enabled-GC diagnostic observed a generation-2 callback interval from measurement t=9.9951839 to 10.0607883 seconds. It crossed the fixed ten-second phase boundary and explains the final thirteen unsent intended occurrences in that run. Other source gaps did not overlap GC. The evidence motivates isolating bounded retained-audit scanning without weakening measurement-validity rules.

- **POLICY-1:** Extend `GCPauseTrace` with `suspend_cyclic_gc=False`. Default diagnostic mode preserves GC policy. Optional suspension disables automatic cyclic collection only inside the source/collector process context and restores its exact previous enabled/disabled state on normal and exceptional exits.
- **POLICY-2:** `run_benchmark` explicitly selects suspension for the bounded timed source audit after preallocation. It does not disable GC in any worker process, invoke `gc.collect` during the timed phase, alter worker scoring, change thread budgets or move the measurement boundary.
- **POLICY-3:** Record prior, during and restored GC states, named policy and remaining diagnostics in `source_gc`. Preserve callback restoration and interval bounds. Reference counting remains active; this policy does not promise that arbitrary application cycles are harmless. The existing maximum-record and duration guards bound the driver workload.
- **POLICY-4:** Keep strict phase-end send misses invalid, keep original TTLs, and exclude drain completions from window goodput. Publish earlier invalid pilots unchanged; compare new isolated pilots under the new recorded driver implementation before freezing formal measurements.

Acceptance verifies suspension and exact restoration from both initially enabled and initially disabled states, callback restoration, exception handling and absence of explicit timed collection. This evidence applies to the test harness only; no serving-capacity claim follows from the unit test.
