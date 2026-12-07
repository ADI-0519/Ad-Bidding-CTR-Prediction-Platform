# Retrospective failure attribution

This new diagnostic does not change the failed SLO or monitoring verdict in the
[original study](KAFKA_STUDY.md). The [exact-integer analysis](../../ctr_platform/trace_diagnostics.py)
streams the original 2.12 GB trace twice and uses the shared strict wire decoder.
Its [acceptance contract](../specs/026-coarse-trace-diagnostics.md) rejects retries,
unknown identities, negative spans and changed deadlines rather than silently
choosing a convenient attempt. See [machine-readable results](failure-attribution.json).

## Observed cohorts

| Measured population | Count | Median input age | Median worker residence | Median output observation span |
|---|---:|---:|---:|---:|
| Timely scored | 1,383,555 | 8.9992 ms | 1.5002 ms | 3.0000 ms |
| Late scored | 37,241 | 187.2362 ms | 8.5231 ms | 107.8774 ms |
| Explicit expiry | 79,204 | 593.8937 ms | 2.0006 ms | 62.3211 ms |

Of the expiry cohort, **78,734 / 79,204 (99.41%)** were already expired at worker
receipt. Of late scores, **35,763 / 37,241 (96.03%)** had result-build timestamps
no later than the epoch deadline. This prioritizes input/output observation and
transport-stage diagnostics before native model optimization; it does not prove
which transport, observer or scheduling component caused the delay.

Primary timely/late classification uses original source/collector monotonic time.
There are **134** scored outcomes whose epoch and monotonic deadline comparisons
disagree near the boundary. Epoch integers are parsed exactly, but exact arithmetic
does not eliminate clock-domain uncertainty.

Input age runs from source emission to receipt recorded **after consume returns**:
it includes encoding, transport, buffering, consume wait and scheduling. Output
observation starts at result construction **before serialization** and ends at
collector observation: it includes remaining result construction, encoding,
enqueue/delivery/fetch and collector scheduling. Neither is pure broker/network
time. Worker residence includes validation/transform/scoring/result preparation,
not only native inference. **Do not add component percentiles** or interpret
different-cohort medians as a serial latency budget.

No measured source was unsent or unresolved in this trace. That is exact delivery
accounting, not proof of constant arrival pacing. The prospective
[arrival controls](../specs/024-arrival-and-observer-controls.md) additionally gate
scheduling lateness and short-window bursts; they do not retroactively alter the
original experiment's recorded validity.

## Reproduce

```shell
python -m ctr_platform diagnose --trace artifacts/kafka-soak-study/runs/consume64-vector-worker4-soak/repeat-00/measurement/observations.jsonl --summary artifacts/kafka-soak-study/runs/consume64-vector-worker4-soak/repeat-00/experiment.json --output artifacts/soak-coarse-diagnostics-new.json
```

Use the configured locked interpreter. Reports refuse overwrite. Trace SHA256:
`55c36d2e41cfde5292504e8eba263ff5b54cad9d70507d730ecedef500eedd53`.
The raw trace remains ignored locally; reconstruct it with the original protocol
only as a new experiment, not as bit-identical traffic timing.
