# Prediction and simulated bidding API

Start the service using the [model quickstart](../README.md#quickstart), then
open `http://127.0.0.1:8000/docs` for the generated request/response schemas.

## Endpoints

| Endpoint | Behaviour |
|---|---|
| `GET /health` | Readiness and loaded bundle identity. |
| `POST /predict` | One to 256 feature dictionaries; ordered CTR probabilities and prediction count. |
| `POST /bid` | One feature dictionary, supplied click value, CPM cap and floor; simulated USD bid/no-bid. |

Example prediction:

```json
{
  "request_id": "example-1",
  "features": [{"I1": 1.0, "C1": "example-category"}]
}
```

Example simulated bid:

```json
{
  "request_id": "example-bid",
  "features": {"I1": 1.0, "C1": "example-category"},
  "value_per_click_micros": 1000000,
  "max_bid_cpm_micros": 5000000,
  "floor_cpm_micros": 1000000,
  "currency": "USD"
}
```

Bid amounts use integer micro-units. A supplied value per click and predicted
CTR determine a capped CPM bid; this does not model an exchange's clearing price,
budget pacing or causal advertising returns. The tiny examples above are not
representative traffic or observed auctions.

## Validation and resource bounds

Both endpoints use the same bundle and feature transform. Missing declared
fields receive explicit missing indicators. Unknown fields, type drift, booleans
and non-finite values fail validation.

Each process loads and warms its model once. Inference runs outside the event
loop through one bounded executor/admission pool. Saturation returns **503**;
local inference-budget expiry returns **504**. A timed-out native call retains
its capacity slot until it actually finishes, preventing hidden unbounded work.

The server's inference budget excludes parsing, network and response-delivery
time. It is not a client-observed latency SLO. The
[HTTP benchmark protocol](HTTP_BENCHMARK.md) measures full-client outcomes
separately. This is a local research service, not an authenticated Internet-facing
production deployment.

Implementation contracts: [bounded prediction](specs/004-bounded-prediction-api.md),
[simulated bidding](specs/006-simulated-value-bidding.md) and
[bounded shutdown](specs/068-bounded-http-shutdown.md).
