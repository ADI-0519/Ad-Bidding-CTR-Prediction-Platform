# New Kafka comparison: clock gate blocked advancement

The [prospective clock precondition](../specs/074-linux-kafka-clock-precondition.md)
was executed once before any new Kafka load. Both model-free Linux probes
completed 120 seconds at a configured 500 Hz, each recording **60,000 samples**.
Both CLI summaries reported **`anomalies_observed`** and exited with code one.
No broker or model-scoring requests were started.

The intended worker/source masks were `{0,2,4,6}` and `{8,10,12,14}` inside one
fresh no-network container with an eight-CPU ceiling and 16 GiB memory. The
immutable image was the same reference image used by the HTTP study. The
container was retained stopped; no host clocks, governors or old experiments
were changed.

## Evidence limitation

Both commands printed successful completion of sampling and an anomalous status.
Their detailed JSON reports could not be exported from temporary container
output before shutdown. The operator retained both exact command/stdout/stderr
receipts and export failures. **Anomaly category, exact anomaly counts and full
runtime/source-proof fields are unavailable**, not assumed zero or reconstructed.
The [machine-readable record](linux-kafka-clock-gate-v1.json) preserves that limit.
The raw original operator result remains unchanged locally.

Either observed anomalies or missing full proof blocks advancement under the
declared gate. The probe was not repeated to obtain a preferred result. This is
a failed clock precondition, not a measured throughput or model failure.

## Consequence

The new Linux absolute-deadline Kafka comparison is **not qualified** on this
environment. A clean finite clock probe would not itself certify future stability;
the unchanged pipeline clock/source/worker controls would still be required.

The successful [HTTP campaign](LINUX_BUDGET_HTTP.md) measures its client budget
with a separate monotonic clock and does not establish cross-process epoch-clock
coherence. Conversely, this gate does not invalidate its completed request,
resource or shutdown observations. Earlier Windows Kafka operating points retain
their own executable checkpoints and controls; they are not relabelled as new
bundle capacity or a completed factorial comparison.
