# Spec 006: simulated single-candidate value bidding

Status: implemented and tested; evidence in [development progress](../DEVELOPMENT.md). Date: 2026-12-05.

## Scope

Add the pure `bid_from_ctr` policy and a single-candidate `POST /bid` endpoint. This is a semi-synthetic value policy layered on the genuine CTR model, not optimal bidding, a real exchange, spend enforcement, currency conversion, or evidence of commercial revenue. Criteo does not supply the assumed value per click.

## Normative requirements

- **POL-1:** `bid_from_ctr(probability, *, value_per_click_micros, max_bid_cpm_micros, floor_cpm_micros=0)` returns a frozen `BidDecision(bid_cpm_micros, reason)`. Probabilities must be finite Python int/float values in [0,1], excluding booleans.
- **POL-2:** All monetary inputs are integer micro-units in one currency, inclusive range [0,1,000,000,000,000]. Reject booleans, fractional numbers, negative values and larger amounts. API currency is fixed to USD; no implicit FX conversion.
- **POL-3:** Value CPM is `1000 * Decimal(str(probability)) * value_per_click_micros`. Compute with sufficient isolated decimal precision, round down to integer micro-units, and cap at `max_bid_cpm_micros`. Never round upward or exceed the cap.
- **POL-4:** A resulting zero bid returns `(0, "no_value")`. A positive candidate below the floor returns `(0, "below_floor")`; a candidate exactly equal to the floor is allowed. Otherwise return the integer candidate and reason `"bid"`. Do not raise a low bid to the floor. Apply the cap before checking the floor.
- **HTTP-1:** `POST /bid` accepts exactly `request_id`, one feature dictionary, `value_per_click_micros`, `max_bid_cpm_micros`, optional `floor_cpm_micros=0`, and optional `currency="USD"`. Feature scalars and identity validation match spec 004; arrays of feature rows are not accepted here.
- **HTTP-BOUNDS:** Both endpoints additionally limit request IDs to 256 characters, each decoded row to 128 feature names, each name to 128 nonempty characters, and string feature values to 4,096 characters. These are decoded validation limits, not an enforced raw HTTP body-size or pre-parsing memory bound.
- **HTTP-2:** Successful responses contain unchanged request ID, `bundle_id`, `ctr`, integer `bid_cpm_micros`, `reason`, `currency="USD"`, and `prediction_count=1`. A policy no-bid is still a successful score, unlike overload/deadline failure.
- **CAP-1:** `/bid` and `/predict` use the same bounded executor/admission helper, one scoring submission per request, and the same timeout/error policy. They do not own independent capacity pools. Timeout slots remain held until actual scoring work finishes.
- **TIME-1:** The existing local service budget includes scoring and bid arithmetic. It is not the benchmark's client-send deadline. No client deadline or bid result is persisted in this increment.

## Acceptance cases

1. Verify CPM versus per-impression units, downward rounding, cap-before-floor, equality at the floor, zero probability/value/cap, and insufficient floor.
2. Reject invalid probabilities and invalid money types/ranges. Results are immutable and arithmetic does not depend on ambient Decimal precision.
3. Compare a real trained bundle's offline CTR with `/bid`; compute the corresponding synthetic bid independently.
4. Reject non-USD currency, batched features, booleans/fractional money, unknown fields and amounts beyond the declared bound.
5. Hold a `/predict` job, observe `/bid` overload, and repeat with endpoints reversed to prove one shared capacity limit. A timed-out `/bid` also holds capacity until actual work ends.
6. Existing spec 004 response and parity tests remain valid. Functional correctness is not throughput or auction-profit evidence.
