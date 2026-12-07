# Development workflow

Build one useful, reviewable increment at a time. Avoid empty service scaffolding and speculative abstractions.

1. **Specify:** write a numbered behaviour contract under [the specification directory](docs/specs/001-result-accounting.md), including scope, edge cases and non-goals.
2. **Test first:** add acceptance cases and run them before implementation. Record why they fail. Prefer deterministic supplied values to sleeps or network tests for pure rules.
3. **Implement:** use explicit types and small cohesive functions. Comments should explain a constraint or trade-off, not narrate each line. Add dependencies only for an implemented requirement.
4. **Verify:** execute the focused tests using the selected environment. Use integration tests when a guarantee depends on the actual transport, database, model or process boundary.
5. **Review:** independently compare the code with its spec. Add a regression case for any concrete issue, then rerun affected tests.
6. **Record:** update [development progress](docs/DEVELOPMENT.md), clearly separating implemented behaviour from planned functionality and unmeasured objectives.

## Current environment and checks

From the repository root, use the pinned Python 3.12 environment and dependency lock:

```shell
uv --system-certs sync --locked --group dev
uv run --no-sync ruff check ctr_platform tests
uv run --no-sync ruff format --check ctr_platform tests
uv run --no-sync pytest --cov=ctr_platform --cov-branch --cov-report=term-missing
```

The accounting module alone still needs only the Python standard library. The full suite uses real tiny trained models and local fixture files; it does not download Criteo, require Kafka or use cloud services. Shared fixtures, transforms, hashing and executor admission must stay single-sourced. Tests do not replace independent review or establish research novelty.

Configured CI has Windows/Python 3.12 unit/static checks and a Linux real-Kafka job enforcing the 90% combined line/branch coverage floor. Record each remote check's exact commit and conclusion separately from local Windows validation; a local pass is not a remote CI result. Use the `CTR_KAFKA_BOOTSTRAP` environment variable for the opt-in real-broker suite, as described in the [streaming guide](docs/STREAMING.md). Passing the default broker-free subset is not the same as passing the full integration coverage gate.

Tests should encode acceptance behaviour and meaningful invariants, not reproduce private implementation details. Check invalid input, boundary equality, conflicting outcomes, duplicate identity and original deadline preservation. Actual retry/delivery guarantees require later fault-injection integration tests; passing a pure function test cannot establish broker durability.

Use the [benchmark protocol](docs/BENCHMARK_PROTOCOL.md) for performance work. Shared CI timings, broker intake and synthetic stub throughput are not measured XGBoost capacity. Do not change the metric definition after seeing results to obtain a desired percentage.

An optional Node-based [independent trace auditor](scripts/audit-trace.mjs) verifies normal benchmark counters and safe-integer monotonic timings without calling the Python aggregator. Its focused subprocess tests skip when Node is unavailable. It is intentionally independent verification, not another implementation of model scoring or fault reconciliation; a matching recount does not override monitoring or SLO failures.
