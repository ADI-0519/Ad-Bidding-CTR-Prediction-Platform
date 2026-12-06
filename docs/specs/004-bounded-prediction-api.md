# Spec 004: bounded prediction API

Status: implemented and tested; validation evidence is recorded in [development progress](../DEVELOPMENT.md). Date: 2026-12-05.

## Scope

Implement `create_app(bundle_path, *, max_in_flight=2, timeout_ms=100)` in `ctr_platform/api.py`. Serve the actual immutable inference bundle from spec 003 through FastAPI. This increment is prediction serving, not bidding, Kafka, authentication, client-send deadline enforcement, or a capacity benchmark.

## Normative requirements

- **LOAD-1:** Load the bundle once per application lifespan and warm it using one all-missing row with its declared feature names. Startup fails if load or warm-up fails. Never load a model per request.
- **HTTP-1:** `POST /predict` accepts exactly `request_id` (a nonblank string) and `features` (one to 256 feature dictionaries). Feature values are strings, integers, finite floats or null; booleans, nested values and unknown top-level fields are rejected. The bundle validates exact feature names and feature-specific values.
- **HTTP-2:** A successful response contains the unchanged request ID, `bundle_id`, ordered `probabilities`, and `prediction_count`. Each row produces exactly one finite probability in [0,1]. Invalid scorer output is a server error, never a partial success.
- **HTTP-3:** `GET /health` returns readiness, bundle identity and configured admission limit. It makes no throughput or free-capacity claim.
- **CAP-1:** At most `max_in_flight` inference jobs are outstanding per process. Admission is fail-fast: saturation returns 503 with `Retry-After`, rather than creating an unbounded executor queue. Configuration must use positive integer concurrency and positive finite milliseconds.
- **CAP-2:** Inference runs outside the event loop in a lifespan-owned bounded executor. An admitted job holds its slot until actual underlying execution finishes, including after a client timeout or cancellation. Cancelling an HTTP wait cannot stop native inference or release its slot early.
- **TIME-1:** The server budget starts when the validated route begins and is `timeout_ms`. A result not available within that budget returns 504 and never later becomes a successful response. This is not the benchmark's client-send deadline: body parsing, network transit and response delivery are outside this local budget. Response serialization can add latency.
- **ERR-1:** Request/feature errors return 422; unexpected scorer failures return a sanitized 500; server-budget expiry returns 504. Internal exception details must not appear in inference error responses. Failure releases capacity only when actual work ends.
- **LIFE-1:** Shutdown closes the executor and waits for submitted jobs. There is no hard cancellation of hung native code; process supervision is outside this increment.

## Acceptance cases

Use TestClient for request/response semantics. Controlled event-blocked scorers are permitted only to establish admission, timeout and error-lifetime behaviour; they are not model or performance evidence. Actual-bundle integration must additionally compare HTTP probabilities with offline inference, including missing and unseen categories.

1. Load/warm once, then serve multiple requests without reloading.
2. Preserve request ID, prediction count and row order for singleton and batch requests.
3. Reject malformed bodies, blank IDs, zero/257 rows, booleans, non-finite numbers and nested features.
4. Reject invalid exact feature schemas with 422 without exposing internal messages.
5. Fail startup on bundle-load failure; reject invalid configuration.
6. Block one controlled inference, reject excess work with 503, then complete the original normally.
7. Return 504 for a blocked inference, keep rejecting additional work until it really finishes, and never return its late score to the timed-out caller.
8. Reject invalid model output and sanitize unexpected failures; subsequent requests can still be admitted.

Run focused acceptance tests before implementation (expected import failure), then after implementation with the selected Python environment and installed locked dependencies. Passing functional tests is not evidence of thousands of requests per second.
