# Spec 036: isolated reference-broker configuration

Status: acceptance tests written before the configuration change. Date: 2026-12-06.

## Purpose and scope

The retained research broker has accumulated test and failed-run namespaces. This is an environment confound to investigate, not an established explanation for earlier performance. Preserve that broker, its volume and all published results. Make a separate prospective reference environment possible without changing serving, source pacing, deadlines, model selection, accounting or any performance gate.

## Contract

- **REF-1:** [Compose](../../infra/compose.yaml) retains the default `ctr-research` project and loopback client port `9092`. One optional `CTR_KAFKA_PORT` variable, defaulting to `9092`, controls the host and container client ports, broker listener, advertised listener and healthcheck together. The reference value is `9094`; controller port `9093` is unchanged. Port selection must avoid the controller port and other occupied ports during operational preflight.
- **REF-2:** The normal project-scoped `kafka-data` volume remains unchanged. Do not give it a fixed global name or mark it external. A separately selected, previously unused Compose project must resolve to a different named volume. Configuration resolution alone does not certify that a project or volume is new.
- **REF-3:** Preserve the pinned Kafka image digest, two-CPU limit, 2 GiB memory limit, JVM heap settings, single-broker replication factors and all other broker settings. Do not reduce delivery durability to improve results.
- **REF-4:** [The clean-reference study configuration](../../configs/kafka-clean-reference-study.json) differs from [the retained reference configuration](../../configs/kafka-reference-study.json) only in bootstrap endpoint: `127.0.0.1:9094`. It adds no performance result and does not replace or retrospectively reinterpret an existing study.
- **REF-5:** Acceptance tests resolve the actual installed Compose model to JSON, without contacting a daemon, creating namespaces, or starting/stopping/deleting containers or volumes. They check default and overridden endpoint coherence, project-scoped mounts, pinned image/resource/durability controls, and exact study-config equivalence apart from bootstrap. Skip the Compose-dependent cases when the Docker executable is absent; the config-file comparison still runs. A present CLI with missing/incompatible Compose is a validation failure, not a silent skip.

## Operational validation remains separate

Before any prospective broker launch, record that the chosen project and its expected volume did not exist; use a different name if they do. Verify the loopback port is free, resolved configuration is coherent, and the new mount cannot refer to the retained volume. After launch, capture image/container/volume identities, creation times, resource limits, bootstrap metadata and initial non-internal topic/partition inventory. Record both environment and source/model/config hashes with the new run. Empty topic inventory alone is not proof of a fresh volume.

Do not delete the old volume or unknown topic namespaces. This increment does not modify failed-run cleanup. Two separate projects still share host resources; namespace isolation does not establish an idle or resource-isolated host. Profile the local audit-capture path before another long Kafka experiment, then preserve all prospective outcomes under a new output directory. A fresh-environment result is not, on its own, a causal speedup estimate or validation of an unsupported CV percentage.

## Acceptance

Run `python -m unittest tests.test_reference_compose -q` with the configured project interpreter. The pre-change red cases must detect the missing reference config and incoherent `9094` override. After the edit, all four test methods must pass on the installed Docker/Compose CLI. No broker runtime is exercised by these tests.

Sources: [Docker project-name precedence and isolation](https://docs.docker.com/compose/how-tos/project-name/), [variable interpolation and defaults](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/), [project-scoped versus explicitly named volumes](https://docs.docker.com/reference/compose-file/volumes/).
