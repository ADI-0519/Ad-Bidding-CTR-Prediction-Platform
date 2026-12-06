# Spec 025: single-candidate HTTP open-loop load evidence

Status: specified; executable evidence must be recorded separately. HTTP has the
existing **100 ms** full client budget, not Kafka's 250 ms budget.

The serving CLI exposes `--access-log` / `--no-access-log`, retaining enabled
access logging by default. Performance runs explicitly fix and report this
control; turning off per-request logs does not change prediction or admission.

- HTTPLOAD-1: Prepare a bounded label-free fixture from shared `parse_record`,
  `load_bundle`, `ModelBundle.predict`, and `bid_from_ctr`. Preserve source,
  bundle-manifest, fixture and harness SHA256 values. Stream only the selected
  canonical rows; hashing the whole file does not claim every row was parsed.
  Offline expected outputs stay in the client fixture, never in HTTP requests.
- HTTPLOAD-2: k6 `constant-arrival-rate`, one scoring POST per iteration, no
  sleeps/application retries/redirect following. One feature row is wrapped in
  a list for `/predict` and used directly for `/bid`. Each request has a unique
  run/phase/iteration identity; independently check its own echoed ID, pinned
  bundle, count=1, probability and offline expected outcome. HTTP 200 alone is
  insufficient. Scored no-bids are useful decisions; 503/504/errors are failures.
- HTTPLOAD-3: Separate warm-up and measured scenarios with a bounded grace
  between them. Warm-up never contributes to measured counters or quantiles.
  Measured grace lets in-flight work finish but is not an extra offered-load
  interval. VUs are preallocated with a declared finite maximum; insufficient
  VUs cause visible dropped iterations, not a reduced denominator.
- HTTPLOAD-4: The denominator is **rate × measured duration**, including k6
  `dropped_iterations{scenario:measure}`. Retain intended, started, completed,
  dropped, unfinished and unaccounted counts. Useful-timely/all-intended must be
  at least 99%; full-client elapsed p99 must be <=100 ms. The elapsed k6 run clock
  spans request construction, blocked/connect/TLS time, complete response and
  semantic validation; `http_req_duration` alone is not this full budget.
- HTTPLOAD-5: Missing/invalid counters, invalid elapsed clock deltas, unaccounted scheduled work, or unfinished
  iterations prevent complete evidence. A numerical SLO pass and zero-drop
  capacity eligibility are separate fields. All drops still count as failures
  in useful-timely/all-intended; capacity eligibility additionally requires zero
  dropped iterations. Request timeout=100 ms and scenario grace=1 second bound
  unfinished work. No quantile is invented when no response completed.
- HTTPLOAD-6: `handleSummary` writes counters, validity/SLO verdicts, actual
  configuration and hashes plus the complete raw k6 summary. Never overwrite
  earlier plans/fixtures/results. Initialization failures retain the prepared
  plan and captured process log; they do not become successful zero-load runs.
  One local generator only; no distributed execution or concurrent endpoint
  capacity claim is implied.

Preparation/semantic-summary tests use real shared model logic plus Node's VM
with mocked k6 transport. Actual binary smoke and HTTP load are separate checks.

Primary references: [constant arrival rate](https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/constant-arrival-rate/),
[dropped iterations](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/dropped-iterations/),
[execution clock](https://grafana.com/docs/k6/latest/javascript-api/k6-execution/),
[bounded grace](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/graceful-stop/),
[custom summaries](https://grafana.com/docs/k6/latest/results-output/end-of-test/custom-summary/).
