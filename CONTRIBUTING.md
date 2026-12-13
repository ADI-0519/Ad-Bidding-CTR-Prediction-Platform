# Contributing

Keep changes small and cohesive. Share feature transforms, artifact hashing,
inference and admission logic rather than introducing parallel implementations.
Comments should explain constraints or trade-offs, not narrate each line.

## Development workflow

1. Define observable behaviour, edge cases and non-goals. Substantial new contracts belong in the [specification index](docs/specs/README.md).
2. Add focused acceptance or regression tests. Prefer deterministic inputs over sleeps for pure rules; exercise actual models, processes, storage or Kafka where the guarantee crosses that boundary.
3. Implement the smallest cohesive change, then run its focused tests and static checks. Add dependencies only for an implemented requirement.
4. Review the diff against the contract. Record actual checks and limitations; do not treat a test pass as a throughput result.

Tests should check meaningful behaviour, not mirror private helper calls. Useful
cases include exact deadline boundaries, malformed input, duplicate/conflicting
identities, replay and capacity-slot lifetime after timeout. An independent
trace recount checks accounting, not whether a run's resource/SLO controls passed.

AI-assisted tooling was used during development. Contributors remain responsible
for understanding the code, reviewing changes and validating experimental claims.

## Local checks

Use Python 3.12 and the committed dependency lock from the repository root:

```shell
uv --system-certs sync --locked --group dev --group research
uv run --no-sync ruff check ctr_platform tests scripts
uv run --no-sync ruff format --check ctr_platform tests scripts
uv run --no-sync pytest -m "not kafka"
```

The broker-free subset uses local fixtures and real tiny trained models, without
downloading Criteo or contacting cloud services. Node-based auditor tests skip
when Node is unavailable. The research dependency group supplies figure tooling.

## Real-Kafka checks and coverage

The full suite additionally includes nine opt-in real-broker tests. Start the
pinned local broker and set `CTR_KAFKA_BOOTSTRAP` as described in the
[streaming guide](docs/STREAMING.md), then run:

```shell
uv run --no-sync pytest --cov=ctr_platform --cov-branch --cov-report=term-missing --cov-fail-under=90
```

Without a configured broker, Kafka tests skip; that is not a full integration
pass. CI runs broker-free checks on Windows/Python 3.12 and the full suite with
Kafka on Linux, enforcing 90% combined line/branch coverage. Report remote CI
results separately from local validation and identify the tested commit.

## Experimental changes

Use the [benchmark protocol](docs/BENCHMARK_PROTOCOL.md) and the relevant frozen
study contract. Preserve unsuccessful runs, model/data/config identities and
original completion rules. A published holdout is not a fresh confirmation;
changing a design requires new prospective controls. Shared CI timing, broker
intake and stub throughput do not establish XGBoost serving capacity.
