# Linux reference: prepare, measure, retain

This optional Docker Desktop/Linux-VM profile uses the **existing Python CLI,
model, Kafka workers and measurement gates**. It does not establish bare-metal,
production, HTTP or SQLite capacity, or a causal Windows-versus-Linux speedup.
Configuration tests and the pinned image build passed. Actual Linux preflight
verified the 32-CPU guest, requested cgroups, read-only source/native `/output`,
Python 3.12.7 and 32 host/Linux model predictions with maximum absolute difference
zero for the identical 25-tree bundle. The initial nested-mount failure was
retained and corrected. **No timed Linux capacity pass is claimed here.** See
[Spec 038](specs/038-linux-reference-runner.md),
[placement controls](specs/040-linux-process-placement.md) and
[comparison guards](specs/039-study-environment-controls.md).

The repository/data/bundles are read-only at `/workspace`. Only the new project's
`reference-output` **Linux named volume** is writable persistently at `/output`;
timed traces do not cross a Windows-host bind. A bounded `/tmp` is transient.
The image contains dependencies, not another installed/copied inference source.
Taskset pins source before Python imports; workers are exec-pinned by the harness,
which checks every live source/worker TID before measurement. Logical CPU masks
are allowances, not exclusive physical-core reservations.

## 1. Prerequisites and a fresh project

Use PowerShell from the repository root. Docker needs Compose 2.24.4+ and a Linux
VM exposing the requested CPU IDs/resources. Existing pilot data and the exact
`artifacts/criteo-pilot-v2` bundle must already exist; this procedure neither
trains nor downloads a model. Do not mutate source/config/bundle files during a
campaign. A failed preflight is evidence to retain, not permission to widen masks.
On any failed preparation, run `Invoke-Reference stop` for this project directly;
the export/holder steps need not have completed. Preserve its files and volumes.

```powershell
$refProject = 'ctr-linux-' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$refExport = Join-Path (Get-Location) "artifacts/$refProject"
if (Test-Path -LiteralPath $refExport) { throw 'Use a new export directory' }
New-Item -ItemType Directory -Path $refExport | Out-Null
$env:CTR_REFERENCE_CLUSTER_ID = [Convert]::ToBase64String([guid]::NewGuid().ToByteArray()).TrimEnd('=').Replace('+', '-').Replace('/', '_')
$refCompose = @('compose', '--project-name', $refProject, '-f', 'infra/compose.yaml', '-f', 'infra/reference-compose.yaml', '--profile', 'reference')
function Invoke-RefDocker { & docker @args; if ($LASTEXITCODE -ne 0) { throw "Docker failed: $args" } }
function Invoke-Reference { Invoke-RefDocker @refCompose @args }
function Write-RefJson($Path, $Value) {
    [IO.File]::WriteAllText($Path, ($Value | ConvertTo-Json -Depth 100), [Text.UTF8Encoding]::new($false))
}
$refVolumeNames = @("${refProject}_kafka-data", "${refProject}_reference-output")
$priorVolumes = @(Invoke-RefDocker volume ls --format '{{.Name}}')
if (@($refVolumeNames | Where-Object { $_ -in $priorVolumes }).Count) { throw 'Reference volumes already exist' }
Write-RefJson "$refExport/session.json" @{ project=$refProject; cluster_id=$env:CTR_REFERENCE_CLUSTER_ID; volumes=$refVolumeNames }
$refConfiguration = (Invoke-Reference config --format json) | ConvertFrom-Json
Write-RefJson "$refExport/compose.json" $refConfiguration
Invoke-Reference build runner
Invoke-Reference up -d --wait kafka
```

Normal builds need no custom CA. If trusted local TLS inspection requires a CA,
supply **only its public PEM**, kept outside Git, through the optional build
secret; do not use an insecure-host/verification bypass:

```powershell
Invoke-RefDocker build --platform linux/amd64 --secret 'id=reference_ca,src=artifacts/reference-build-ca.pem' -f infra/Dockerfile.reference -t ctr-platform-reference:py3127-uv0135 .
```

This replaces the `build runner` step above. The secret augments Debian roots in
a temporary build-only trust bundle; it is not COPYed or persisted. Python/uv
image digests and the Python dependency lock remain fixed. Retain the built image
ID and installed OS-package versions; the lockfile does not freeze apt mirrors.

## 2. Capture actual broker/runner evidence before measurement

The temporary holder below mounts the same native volume/resources but starts
no scoring workload. It permits copying evidence into `/output` without writing
to source. Record actual cgroups, not just intended Compose settings.

```powershell
$refBroker = (Invoke-Reference ps -q kafka).Trim()
$refProbe = "$refProject-preflight"
Invoke-Reference run -d --no-deps --name $refProbe --entrypoint /bin/sleep runner infinity
$brokerInspect = (Invoke-RefDocker inspect $refBroker | ConvertFrom-Json)[0]
$runnerInspect = (Invoke-RefDocker inspect $refProbe | ConvertFrom-Json)[0]
Write-RefJson "$refExport/broker-inspect.json" $brokerInspect
Write-RefJson "$refExport/runner-inspect.json" $runnerInspect
function Get-RefResources($Container) {
    $lines = @(Invoke-RefDocker exec $Container /bin/cat /sys/fs/cgroup/cpuset.cpus.effective /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max)
    if ($lines.Count -ne 3) { throw 'Incomplete cgroup evidence' }
    return @{ cpuset_cpus=$lines[0].Trim(); cpu_max=$lines[1].Trim(); memory_max=$lines[2].Trim() }
}
function Assert-RefResources($Observed, $Mask, $Cpus, $Bytes) {
    $quota = $Observed.cpu_max -split '\s+'
    if ($quota.Count -ne 2 -or $quota[0] -eq 'max' -or $Observed.memory_max -eq 'max') { throw 'Expected finite resource limits' }
    if ($Observed.cpuset_cpus -ne $Mask -or ([double]$quota[0] / [double]$quota[1]) -ne $Cpus -or [long]$Observed.memory_max -ne $Bytes) { throw 'Actual resources differ from reference' }
}
$brokerResources = Get-RefResources $refBroker
$runnerResources = Get-RefResources $refProbe
Assert-RefResources $brokerResources '16,18' 2 (2GB)
Assert-RefResources $runnerResources '0,2,4,6,8,10,12,14' 8 (16GB)
$brokerEvidence = @{
    format_version=1; bootstrap_servers='kafka:19092'
    image_digest=$brokerInspect.Config.Image
    compose_configuration=$refConfiguration
    resources=@{ broker=$brokerResources; runner=$runnerResources }
    broker_container_id=$refBroker; broker_image_id=$brokerInspect.Image
    runner_image_id=$runnerInspect.Image
    scope='Docker Desktop Linux VM; logical CPU allowances, not exclusive host reservations'
}
Write-RefJson "$refExport/broker-environment.json" $brokerEvidence
Invoke-RefDocker cp "$refExport/broker-environment.json" "${refProbe}:/output/broker-environment.json"
$initialTopics = @(Invoke-RefDocker exec $refBroker /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:19092 --list)
Write-RefJson "$refExport/initial-topics.json" @{ topics=$initialTopics }
if (@($initialTopics | Where-Object { $_ -and -not $_.StartsWith('__') }).Count) { throw 'Broker is not fresh' }
Write-RefJson "$refExport/import-smoke.json" @{ lines=@(Invoke-RefDocker exec $refProbe taskset --cpu-list '8,10,12,14' /opt/venv/bin/python -c 'import os,sys,ctr_platform,numpy,xgboost; print(sys.version); print(ctr_platform.__file__); print(sorted(os.sched_getaffinity(0)))') }
Write-RefJson "$refExport/os-packages.json" @{ lines=@(Invoke-RefDocker exec $refProbe /usr/bin/dpkg-query -W ca-certificates libgomp1 libstdc++6 util-linux) }
$hostGolden = (uv run --no-sync ctr-platform predict --bundle artifacts/criteo-pilot-v2 --input examples/features.json) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Host golden prediction failed' }
$linuxGolden = (Invoke-RefDocker exec $refProbe taskset --cpu-list '8,10,12,14' /opt/venv/bin/python -m ctr_platform predict --bundle artifacts/criteo-pilot-v2 --input examples/features.json) | ConvertFrom-Json
if ($hostGolden.bundle_id -ne $linuxGolden.bundle_id -or $hostGolden.prediction_count -ne $linuxGolden.prediction_count) { throw 'Native bundle identity/count differs' }
for ($index=0; $index -lt $hostGolden.prediction_count; $index++) {
    if ([Math]::Abs($hostGolden.probabilities[$index] - $linuxGolden.probabilities[$index]) -gt 1e-7) { throw 'Cross-platform native prediction differs' }
}
Write-RefJson "$refExport/golden-parity.json" @{ host=$hostGolden; linux=$linuxGolden; tolerance=1e-7; scope='Two supplied examples, not quality or capacity' }
$roundtripCode = @'
import json, time, uuid
from confluent_kafka import Consumer, Producer
from ctr_platform.kafka import TopicSet, create_topics, delete_topics, producer_settings, consumer_settings
bootstrap = 'kafka:19092'
prefix = 'reference-probe-' + uuid.uuid4().hex[:12]
topics = TopicSet.named(prefix)
create_topics(bootstrap, topics, partitions=1)
consumer = None
try:
    errors = []
    producer = Producer(producer_settings(bootstrap, prefix))
    producer.produce(topics.input, value=b'probe', on_delivery=lambda error, _: errors.append(str(error)) if error else None)
    assert producer.flush(10) == 0 and not errors, errors
    consumer = Consumer(consumer_settings(bootstrap, prefix))
    consumer.subscribe([topics.input])
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        message = consumer.poll(0.1)
        if message is not None:
            assert not message.error(), message.error()
            assert message.value() == b'probe'
            break
    else:
        raise TimeoutError('native broker round-trip timed out')
    print(json.dumps({'round_trip': True, 'probe_prefix': prefix}))
finally:
    if consumer is not None:
        consumer.close()
    delete_topics(bootstrap, topics)
'@
Write-RefJson "$refExport/broker-roundtrip.json" @{ result=((Invoke-RefDocker exec $refProbe taskset --cpu-list '8,10,12,14' /opt/venv/bin/python -c $roundtripCode) | ConvertFrom-Json) }
Invoke-RefDocker stop $refProbe
```

Retain the smoke output: Python must be 3.12.7, source must be under `/workspace`,
and initial affinity must be `[8,10,12,14]`. The two-example native parity smoke
is not an exhaustive feature-contract check. The broker probe creates/deletes
only its own three exact topic names; its test group may leave internal metadata.
An import/list-topics check alone is insufficient. The actual every-TID readiness checks
and immutable broker-evidence hash must pass before a timed cohort is accepted.
Do not replace this evidence file during a study.

## 3. Execute only the next eligible stage

Start with the fixed diagnostic. Its data/model paths resolve below `/workspace`;
broker evidence and all outputs resolve on `/output`.

```powershell
Invoke-Reference run --no-deps --name "$refProject-study" runner -m ctr_platform study --config configs/kafka-linux-pilot-study.json --output /output/study
Invoke-Reference run --no-deps --name "$refProject-analysis" runner -m ctr_platform analyze --study /output/study --output /output/analysis --plots
```

Exit code alone is not a performance verdict. Require complete accounting,
`all_evidence_valid`/per-run `claim_valid`, faithful source starts, fresh complete
monitoring, correct worker diagnostics, and **both** at least 99% service deadline
success and p99 at most 250 ms. Inspect per-partition lag and worker-memory trends;
cohort/drain completion is not in-window goodput. Stop and diagnose if controls
fail; do not relax the source gate, TTL, queue bound or denominator.

After a passing diagnostic, first [export and stop that campaign](#4-export-then-stop-only-this-project),
then prepare a **new fresh campaign** with the same procedure and choose its
frozen configuration. All profiles publish host port 9094, so campaigns must not
be started concurrently on that port.

| Configuration | Scope |
|---|---|
| [kafka-linux-pilot-study.json](../configs/kafka-linux-pilot-study.json) | 120 s warm-up, 120 s measurement, 15 s drain |
| [kafka-linux-reference-study.json](../configs/kafka-linux-reference-study.json) | 120 s warm-up, 600 s measurement, 15 s drain |
| [kafka-linux-paired-study.json](../configs/kafka-linux-paired-study.json) | Five randomized blocks of scalar-one/vector-one/vector-four workers; 15 declared cases |

The paired study keeps one captured environment across all cases. Do not change
source/model/config or recapture broker evidence midway. Publish every planned
outcome, including failures, and distinguish an offered-point observation from
maximum capacity. The original 25-tree bundle and newer 400-tree bundle are not
interchangeable performance evidence. No ML holdout evaluation is repeated here.

## 4. Export, then stop only this project

Containers and named volumes are retained for inspection. The stopped holder can
be restarted **after measurement** to export the native filesystem without a hot
path Windows bind. Never overwrite an earlier export or use volume prune/down-v.

```powershell
$refRaw = Join-Path $refExport 'raw'
if (Test-Path -LiteralPath $refRaw) { throw 'Export already exists' }
New-Item -ItemType Directory -Path $refRaw | Out-Null
Invoke-RefDocker start $refProbe
Invoke-RefDocker cp "${refProbe}:/output/." $refRaw
Invoke-RefDocker stop $refProbe
Invoke-RefDocker inspect "$refProject-study" | Out-File -LiteralPath "$refExport/study-container-inspect.json" -Encoding utf8
Invoke-Reference stop
```

Preserve resolved Compose, container/image IDs, resource observations, original
inputs/seals, raw traces, profiles, run summaries and failure journals. Run the
existing [independent trace auditor](../scripts/audit-trace.mjs) on exported traces
outside timed execution. Analyse only compatible fixed-environment contrasts;
this new Linux topology is not a controlled OS-only comparison with old Windows
results. No old project, volume or historical report is deleted by this guide.

## Primary control references

Docker documents [CPU/memory constraints](https://docs.docker.com/engine/containers/resource_constraints/)
and [managed-volume storage](https://docs.docker.com/engine/storage/volumes/).
The kernel documents [cgroup-v2 effective CPU sets and resource controllers](https://www.kernel.org/doc/html/latest/admin-guide/cgroup-v2.html):
requested CPUs can differ from actually available CPUs, which is why preflight
reads kernel files. uv documents [system/custom certificate trust](https://docs.astral.sh/uv/concepts/authentication/certificates/);
verification stays enabled and the optional bundle includes normal Debian roots.
