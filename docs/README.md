# Documentation guide

## Start here

1. [Project scope](SCOPE.md): research questions, implemented system and boundaries.
2. [Budget-specific selection](results/BUDGET_SELECTION_STUDY.md): held-out probability quality versus measured inference cost.
3. [Linux HTTP study](results/LINUX_BUDGET_HTTP.md): matched deployment of those selected artifacts and a separate ten-minute operating point.
4. [Results index](results/README.md): earlier studies, failures and unresolved controls.

## Run and inspect the system

| Guide | Purpose |
|---|---|
| [Quickstart](../README.md#quickstart) | Acquire a bounded pilot, train a bundle and serve predictions. |
| [API](API.md) | Prediction/bid examples, validation, admission and timeout semantics. |
| [Kafka streaming](STREAMING.md) | Broker startup, scoring, replay, collection and supervised experiments. |
| [HTTP benchmarking](HTTP_BENCHMARK.md) | Open-loop client workload, accounting and completion boundaries. |
| [Native Windows studies](NATIVE_STUDY.md) | Reusable native launcher and owned process placement. |
| [Linux Kafka reference](LINUX_REFERENCE.md) | Container preparation, resource evidence and export. |
| [Resource observer](RESOURCE_OBSERVER.md) | Monitoring cost, placement and lifecycle. |
| [Clock diagnostics](CLOCK_DIAGNOSTIC.md) | Sampled epoch/interval-clock preflight and its limits. |

## Methods and implementation history

- [Specifications](specs/README.md) group the behaviour contracts by subsystem.
- [Contributing](../CONTRIBUTING.md) describes focused validation and real-Kafka checks.
- [Benchmark protocol](BENCHMARK_PROTOCOL.md) records the original design space; individual studies retain their own frozen gates.
- [Research sources](RESEARCH_SOURCES.md) distinguish primary-source background from measured results.
- [Original research plan](RESEARCH_PLAN.md), [expanded-ML protocol](ML_FOLLOWUP.md) and [development log](DEVELOPMENT.md) record historical decisions, not a current task list.

## Reproduction

Reports describe their recorded executable checkpoint. Byte-sealed historical
stages require that checkpoint and its retained artifacts/capsule; later cleanup
refactors do not retrain models or reinterpret those results. Each report links
its protocol, aggregate evidence and required inputs. Raw data, model bundles
and large run traces are not part of the Git repository.

Fresh output directories prevent accidental overwriting, but do not make an
already exposed holdout an independent confirmation again. Prediction-quality
samples, repeated encoded-row timings, HTTP requests and Kafka observations
have different roles and denominators.
