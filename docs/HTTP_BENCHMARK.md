# Genuine HTTP open-loop benchmark

This is a separate path from Kafka: a scoring POST completes only when the
client receives and validates its own response. Kafka throughput does not prove
HTTP throughput. The primary HTTP budget remains **100 ms**, with at least 99%
useful timely outcomes over **all intended scheduled arrivals**, not merely HTTP
200s or iterations that happened to start. This document is a runnable protocol,
not a capacity result.

Implementation: [preparer](../scripts/prepare-http-load.py),
[k6 harness](../scripts/http-load.js), [spec 025](specs/025-http-open-loop.md),
[rate points](../configs/http-reference.json), [tests](../tests/test_http_load.py).

## Workload and evidence boundaries

- Exactly one candidate and one scoring POST per iteration. `/predict` sends a
  one-row list; `/bid` sends that same feature row and declared synthetic policy
  inputs. Neither sends click labels or offline expected predictions.
- Fixtures use the project's shared canonical parser, model loader/scorer and
  integer-money policy. Each response independently validates its own request ID,
  immutable bundle ID, count=1, finite probability within 1e-7 of the shared
  offline result, and (for bids) exact bid/reason/currency. A scored no-bid is a
  useful decision; 503, 504, transport errors and semantically wrong 200s fail.
- `constant-arrival-rate` starts independently of prior responses. k6 can drop
  arrivals when no VU is free; those remain in the denominator. The script never
  sleeps, retries application requests or follows redirects.
  Before construction and again immediately before POST, admission checks k6's
  elapsed scenario progress is in [0,1) and the local actual-iteration ID is below
  rate times duration. This prevents a timer/cancellation boundary invocation
  from creating an extra request. Suppressed late/overcap invocations are visible
  counters, not extra intended arrivals or silently ignored HTTP responses.
- Warm-up and measurement are distinct scenarios, separated by one second of
  bounded warm-up grace. Warm-up cannot enter measured custom counters/quantiles.
  Measured grace does not increase the rate denominator. Requests time out after
  100 ms; scenario grace is one second.
- Full-client elapsed time uses k6's execution-run clock around request
  construction, blocked/connect/TLS time, full response and semantic validation.
  Built-in `http_req_duration` excludes some waiting and is not the complete
  budget. Latency quantiles describe completed attempts, including failures;
  dropped/absent work has no fabricated latency.

## Local smoke

Use a separately running API with the **same frozen bundle** and record its
command, worker count, admission limit, 100 ms server budget, CPU allocation,
access-log setting and host activity. API configuration is not discovered or
silently changed by this harness. For example, the existing CLI can serve:

```powershell
uv run --locked ctr-platform serve --bundle artifacts/criteo-pilot-v2 --host 127.0.0.1 --port 8000 --max-in-flight 2 --timeout-ms 100 --no-access-log
```

Prepare an exclusive run directory (all paths below are repository-relative):

```powershell
.venv/Scripts/python.exe scripts/prepare-http-load.py --data data/criteo-pilot/records.jsonl --bundle artifacts/criteo-pilot-v2 --output artifacts/http-smoke-predict --endpoint /predict --rate 5 --warmup-seconds 1 --measure-seconds 2 --rows 32 --preallocated-vus 4 --max-vus 8
$env:HTTP_PLAN = (Resolve-Path 'artifacts/http-smoke-predict/run-plan.json').Path
$k6Binary = (Resolve-Path 'artifacts/tools/k6/v2.4.0/k6-v2.4.0-windows-amd64/k6.exe').Path
& $k6Binary run scripts/http-load.js *> artifacts/http-smoke-predict/k6.log
```

The local k6 version is an example of the pinned, checksum-verified binary used
for execution. Record its version and official archive checksum alongside each
study. No remote JS dependency is fetched by the harness.

Repeat with `/bid` and a **new** directory. A smoke establishes executable request
semantics and artifact creation, not sustained capacity. The preparer refuses an
existing directory; the harness refuses an existing summary or a changed
fixture/script checksum. `HTTP_SUMMARY` may name a different *new* output path.

## Rate sweep and confirmatory work

The [reference rates](../configs/http-reference.json) are 100, 500, 1,000, 2,000
and 2,500 requests/s, separately for each endpoint. Begin with a low-rate smoke,
then run ascending exploratory points with a fixed server/generator/bundle.
Preallocate 256 VUs with a maximum of 512 for the reference sweep; this is a
bounded candidate configuration, not a guarantee that the generator keeps up.
Record generator CPU, achieved starts and dropped iterations. Do not silently
increase the VU cap halfway through a comparison.

Choose confirmatory points from development runs, then freeze configuration and
repeat them independently with randomized/interleaved order. A 20-second point is
exploration. A sustained claim additionally needs a predeclared longer run with
stable memory/CPU, achieved arrivals, acceptable tails and complete accounting.
Co-located source/server results must remain labelled loopback/shared-host.

## Reading the result

`http-summary.json` retains the full raw k6 summary plus exact hashes and workload
configuration. Intended = rate × measured seconds; all dropped and unfinished
arrivals remain failures. A complete counter audit requires started+dropped to
equal intended, all started iterations to finish their metric writes, and no
invalid elapsed-clock observations. `slo_pass` requires that
audit, useful-timely/intended >=99% and full-client p99 <=100 ms.
`capacity_claim_eligible` additionally requires **zero dropped iterations**;
achieving a ratio with a generator shortfall is not full offered-rate evidence.

k6 thresholds require started and completed counts to equal intended, in addition
to the deadline, useful-outcome, clock and zero-drop checks. Retain every failed
run directory and log. Missing initialization/summary artifacts are explicit failed attempts, not
zero-load successes. Counter bounds or interrupted iterations cannot be repaired
by deleting failures or replacing the denominator with successful starts.

Report useful timely cohort outcomes/s separately from a steady-state completion
window: the current cohort rate includes requests finishing in bounded grace and
is not labelled pure in-window goodput. No HTTP result establishes live exchange
integration, real advertising revenue, population CTR calibration or a 12%
prediction-reliability improvement.

## Primary documentation

[k6 constant arrival rate](https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/constant-arrival-rate/),
[dropped iterations](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/dropped-iterations/),
[execution clock and iteration IDs](https://grafana.com/docs/k6/latest/javascript-api/k6-execution/),
[bounded graceful stop](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/graceful-stop/),
[custom summary semantics](https://grafana.com/docs/k6/latest/results-output/end-of-test/custom-summary/).
