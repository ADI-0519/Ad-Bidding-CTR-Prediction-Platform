# Spec 038: isolated Linux reference runner, unchanged inference pipeline

Status: implemented after missing-file and TLS-contract red/green checks.
Image/Compose contracts and actual image build/preflight passed; preflight
verified cgroups, read-only/native-volume layout, pinned runtime and 32 native
cross-platform predictions. Timed capacity/optimisation evidence remains separate.
The specification and acceptance tests preceded implementation.

The user authorised publication, sustained validation and controlled optimisation.
Windows full-pipeline diagnostics still fail source-fidelity controls despite
timely scored cohorts. This profile changes the execution environment explicitly;
it is not a new model, Kafka transport, pacer, serializer or scheduler, nor proof
that an OS or filesystem caused historical failures.

## Container and source contract

- LNX-1: Pin official `python:3.12.7-slim-bookworm` and uv `0.13.5` image index
  digests. Build only the locked Python dependencies, dev and research groups,
  with `uv sync --locked --no-install-project --no-python-downloads` and the
  existing `/usr/local/bin/python3.12`. Install Linux `libgomp1` and `util-linux`
  runtime packages (and C++/CA runtime support). Dependency downloads use uv's
  system certificate trust without disabling TLS validation. An optional
  BuildKit `reference_ca` secret may supply a locally trusted public inspection
  CA: combine it with Debian roots in a temporary build-only `SSL_CERT_FILE`,
  remove that bundle on exit, and never COPY the certificate into the context or
  persist a verification bypass. Normal builds require no secret.
  Record the built image and OS-package versions: Python's
  lockfile does not freeze Debian repositories.
- LNX-2: Copy only project metadata/lock files into the image, never source,
  downloaded data, models, historical artifacts, host virtual environments or
  Git internals. Root owns an explicit build-context allowlist. The image's
  `/opt/venv` is not shadowed by a Windows virtual environment.
- LNX-3: Mount the repository at `/workspace` read-only and use
  `PYTHONPATH=/workspace`, preserving the actual source-root and relative
  data/bundle/config semantics of the existing CLI. The only writable persistent
  mount is the new project's `reference-output` named volume, mounted at
  `/output`; timed trace writes use the Linux VM
  filesystem, not a Windows-host bind/desktop filesystem bridge. Root exports
  retained outputs after runs. Source/data/model reads occur before measurement.
  Root filesystem is read-only; a bounded 256 MiB temporary filesystem supports
  transient runtime/cache files. No Docker socket, writable source/host-output
  bind or hidden installed source copy.
  Create `/output` in the image after dependency installation, not underneath a
  read-only host bind: the first preparation attempt exposed that absent nested
  mountpoints cannot be created there. Its stopped project/volumes are retained.
- LNX-4: The optional `reference` runner profile permits Linux logical CPUs
  `0,2,4,6,8,10,12,14`, quota eight CPUs and 16 GiB memory. Native thread limits
  remain one. The entrypoint is `taskset --cpu-list 8,10,12,14
  /opt/venv/bin/python`, before NumPy/XGBoost imports; default arguments invoke
  the existing CLI help. Actual studies use that same interpreter/CLI.
  `CTR_REFERENCE_CPU_IDS` declares the eight-CPU budget for separately owned
  cgroup validation and worker-before-exec/all-live-TID placement checks. Pinning
  only a Linux process leader after libraries create threads is insufficient.

## Broker overlay and evidence

`infra/reference-compose.yaml` layers on the unchanged development Compose file.
Its explicit port-list override removes the inherited 9092 mapping: expose only
loopback 9094, keep its health probe coherent, and add the internal client
listener advertised as `kafka:19092`. Controller 9093 is unchanged. The runner
uses that internal bootstrap, not its own loopback address.

Preserve the pinned Kafka 4.4.0 image, two-CPU quota, 2 GiB memory, JVM heap,
RF=1/min-ISR settings, retained replay and project-scoped named volume. The
reference broker additionally permits logical CPUs `16,18`, distinct from the
runner set. These are Linux-guest allowances, not exclusive physical-core or
whole-host reservations. The new topology cannot support a causal OS-speedup
claim. Use a fresh explicit Compose project; never delete old volumes/evidence.

Before timed runs, root records resolved Compose, image/runtime/dependency and
cgroup facts; confirms source imports from the read-only bind, correct CPU/TID
placement, portable native-bundle parity, real broker metadata/round-trip and
fresh initial broker state. A real image build/runtime smoke is separate from
configuration tests. Freeze source/config/model/data/controls before diagnostic,
reference and paired optimisation experiments. Preserve every outcome, including
Linux failures; unchanged fidelity/SLO/accounting gates decide eligibility.

Acceptance resolves the actual merged Compose model without starting containers.
It checks explicit resource/mount/CPU/listener controls, separate project-scoped
broker/output volumes and the unchanged default profile. Dockerfile checks cover
immutable image references, locked dependency-only installation, explicit context
inputs and pre-import entrypoint ordering. No unit test downloads images/data or
starts a benchmark.

Sources: [Compose merge/override semantics](https://docs.docker.com/reference/compose-file/merge/),
[uv Docker integration](https://docs.astral.sh/uv/guides/integration/docker/),
[Compose CPU/resource fields](https://docs.docker.com/reference/compose-file/container-spec/),
[kernel cgroup-v2 effective resources](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html),
[uv certificate trust](https://docs.astral.sh/uv/concepts/authentication/certificates/).
