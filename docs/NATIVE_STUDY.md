# Native Windows study: one reusable launch path

> **Historical native-runner recipe.** Selected-model qualification and three
> ten-minute operating points were subsequently recorded in the
> [selected-model study](results/SELECTED_MODEL_ABLATION.md). Those executions do
> not certify every configuration below; use the [results index](results/README.md)
> to identify each measured checkpoint and its completion boundary.

The [launcher](../ctr_platform/native_study.py) wraps the existing study harness;
it does not implement another benchmark or start/stop Docker. Its focused tests
use process/harness doubles. The manual recipe below is not a claim that this
new complete recipe or any selected-400-tree qualification has already run.

Use PowerShell from the repository root, the locked Python 3.12 environment,
Docker/Compose and Node. The existing 40,000-row source and frozen selected bundle
must be present locally; this procedure performs no training, downloads or
held-out evaluation. Their acquisition/development provenance is documented in
[the ML report](results/EXPANDED_ML.md). Local bundle cache path:
`artifacts/ml-expanded-v1/development/bundle`; expected bundle ID:
`5e364e27365a19ffee10461df33066615a399369845fe62bfde42f169161681b`.

## 1. Manually prepare a fresh broker, preserving other projects

These commands use `docker` / `docker compose`. Use a previously unused project
and volume, not the retained `ctr-research` project. The base profile pins the
Kafka image, two-CPU quota and 2 GiB memory. Namespace separation is not an idle
or exclusive host guarantee. The default cluster ID alone does not prove
freshness: preserve the volume/container/inventory evidence.

```powershell
function Invoke-NativeDocker {
    $result = & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker failed: $args" }
    return $result
}
function Write-NativeJson($Path, $Value) {
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes(($Value | ConvertTo-Json -Depth 100))
    $stream = [IO.File]::Open($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
}
$nativeProject = 'ctr-native-' + [guid]::NewGuid().ToString('N').Substring(0, 10)
$nativeCapture = Join-Path (Get-Location) "artifacts/$nativeProject-capture"
if (Test-Path -LiteralPath $nativeCapture) { throw 'Use a new capture directory' }
if (Get-NetTCPConnection -LocalPort 9094 -State Listen -ErrorAction SilentlyContinue) { throw 'Port 9094 is occupied' }
$nativeVolume = "${nativeProject}_kafka-data"
$knownVolumes = @(Invoke-NativeDocker volume ls --format '{{.Name}}')
if ($nativeVolume -in $knownVolumes) { throw 'Volume already exists' }
New-Item -ItemType Directory -Path $nativeCapture | Out-Null
$env:CTR_KAFKA_PORT = '9094'
$nativeCompose = @('compose', '--project-name', $nativeProject, '-f', 'infra/compose.yaml')
$nativeResolved = (Invoke-NativeDocker @nativeCompose config --format json) | ConvertFrom-Json
Write-NativeJson "$nativeCapture/compose.json" $nativeResolved
Invoke-NativeDocker @nativeCompose up -d --wait kafka
$nativeBroker = (Invoke-NativeDocker @nativeCompose ps -q kafka).Trim()
$nativeInspect = (Invoke-NativeDocker inspect $nativeBroker | ConvertFrom-Json)[0]
$nativeVolumeInspect = (Invoke-NativeDocker volume inspect $nativeVolume | ConvertFrom-Json)[0]
$nativeCgroups = @(Invoke-NativeDocker exec $nativeBroker /bin/cat /sys/fs/cgroup/cpuset.cpus.effective /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max)
if ($nativeCgroups.Count -ne 3) { throw 'Incomplete actual cgroup evidence' }
$nativeQuota = $nativeCgroups[1].Trim() -split '\s+'
if ($nativeQuota.Count -ne 2 -or $nativeQuota[0] -eq 'max' -or ([double]$nativeQuota[0] / [double]$nativeQuota[1]) -ne 2 -or [long]$nativeCgroups[2].Trim() -ne 2147483648) { throw 'Actual broker limits differ' }
$nativeTopics = @(Invoke-NativeDocker exec $nativeBroker /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9094 --list)
Write-NativeJson "$nativeCapture/initial-topics.json" @{ topics=$nativeTopics }
if (@($nativeTopics | Where-Object { $_ -and -not $_.StartsWith('__') }).Count) { throw 'Unexpected noninternal topics' }
$nativeBrokerCapture = @{
    bootstrap_servers='127.0.0.1:9094'
    image_digest=$nativeInspect.Config.Image
    compose_configuration=$nativeResolved
    resources=@{ broker=@{
        kind='cgroup_v2'; cpuset_cpus=$nativeCgroups[0].Trim()
        cpu_max=$nativeCgroups[1].Trim(); memory_max=$nativeCgroups[2].Trim()
    } }
    broker_inspect=$nativeInspect; volume_inspect=$nativeVolumeInspect
    capture_scope='Actual broker observations; not authenticated freshness, idle-host or exclusive-core proof'
}
Write-NativeJson "$nativeCapture/broker-capture.json" $nativeBrokerCapture
```

Keep all captures, including failures. Do not copy a prior container's readouts
or add a fake `resources.runner` section. Broker cpuset IDs refer to the Docker
Linux guest, not Windows host CPU numbers.

## 2. Verify the native endpoint, not just container health

Use a native producer/consumer echo before any timed qualification. The probe
creates and deletes only its own three exact topic names; it is not a load test.

```powershell
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$nativeEcho = @'
import json, time, uuid
from confluent_kafka import Consumer, Producer
from ctr_platform.kafka import TopicSet, create_topics, delete_topics, producer_settings, consumer_settings
bootstrap = "127.0.0.1:9094"
topics = TopicSet.named("native-echo-" + uuid.uuid4().hex[:12])
create_topics(bootstrap, topics, partitions=1)
consumer = None
try:
    errors = []
    producer = Producer(producer_settings(bootstrap, "native-echo"))
    producer.produce(topics.input, value=b"echo", on_delivery=lambda error, _: errors.append(str(error)) if error else None)
    assert producer.flush(10) == 0 and not errors, errors
    consumer = Consumer(consumer_settings(bootstrap, "native-echo-" + uuid.uuid4().hex))
    consumer.subscribe([topics.input])
    deadline = time.perf_counter() + 15
    while time.perf_counter() < deadline:
        message = consumer.poll(0.1)
        if message is not None:
            assert not message.error() and message.value() == b"echo"
            break
    else:
        raise TimeoutError("native round trip timed out")
    print(json.dumps({"round_trip": True, "probe_topic": topics.input}))
finally:
    if consumer is not None:
        consumer.close()
    delete_topics(bootstrap, topics)
'@
$nativeEchoResult = ($nativeEcho | & .venv/Scripts/python.exe -) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $nativeEchoResult.round_trip -ne $true) { throw 'Native echo failed' }
Write-NativeJson "$nativeCapture/native-echo.json" $nativeEchoResult
```

## 3. Launch only the next declared stage

The helper requires original plans with omitted/null `broker_environment_path`.
It validates the plan and captured broker data, creates a format-2 host ledger
using actual runtime observations, and binds only its path into an effective
copy. Native quota/memory/ancestor constraints stay explicitly unverified/null.
Original inputs are not overwritten. Every output generation must be new.

The selected plans declare source `[8,10,12,14]` and workers `[0,2,4,6]`. The helper
will only **narrow** its own original affinity, never grant itself CPUs outside
that allowance. Ordinary terminals normally expose the required union. A tool
terminal restricted to two CPUs needs an explicitly prepared owning shell with
the declared union before invocation; an affinity allowance is not a CPU quota
or an exclusive reservation. Do not silently widen arbitrary process budgets.
The helper records its original mask, requested/observed union and final restore.
It explicitly sets native thread variables to 1 and restores their prior values;
already loaded libraries cannot be certified retroactively.

For the declared reference budget, an operator can prepare **their own owning
PowerShell process** with the eight-CPU union before starting Python. This is an
explicit setup step, not an automatic allowance expansion inside the helper.
`0x5555` represents exactly host IDs `[0,2,4,6,8,10,12,14]` in this recipe. If the
OS refuses the change, stop; no quota/ancestor-limit verification is implied.

```powershell
$nativeOwner = [Diagnostics.Process]::GetCurrentProcess()
$nativeOwnerOriginal = $nativeOwner.ProcessorAffinity
try {
    $nativeOwner.ProcessorAffinity = [IntPtr]0x5555
    & .venv/Scripts/python.exe -m ctr_platform.native_study --config configs/kafka-selected400-qualification.json --broker-capture "$nativeCapture/broker-capture.json" --output artifacts/selected400-qualification-v1
    if ($LASTEXITCODE -ne 0) { throw 'Native launcher failed; retain its output' }
} finally {
    $nativeOwner.ProcessorAffinity = $nativeOwnerOriginal
}
```

Output contains `environment.json`, `effective-config.json`, `launch-start.json`,
`launch-complete.json` and the **unchanged harness** under `study/`. Inspect its
plan/status, each experiment, measurement summary, worker diagnostics and process
observer evidence. Completion/exit code zero is not a source/SLO pass. Qualification
also needs ≥99% timely success and scored p99 ≤250 ms, all measurement controls,
and the independent [trace auditor](../scripts/audit-trace.mjs) after capture closes.
Do not mutate code/config/data/bundles, hash huge traces or run other benchmarks
during timed work. Preserve failed generations and never rerun to seek a pass.

After A's capture is closed and no other timed workload is active, retain an
independent recount (the optional 8 GiB heap is for this untimed audit only):

```powershell
$nativeCase = 'artifacts/selected400-qualification-v1/study/runs/b64-vector-w4/repeat-00'
$nativeAuditPath = 'artifacts/selected400-qualification-v1/independent-audit.json'
if (Test-Path -LiteralPath $nativeAuditPath) { throw 'Do not overwrite a previous audit' }
$nativeAudit = (& node --max-old-space-size=8192 scripts/audit-trace.mjs --trace "$nativeCase/measurement/observations.jsonl" --summary "$nativeCase/experiment.json" --max-events 2000000) | ConvertFrom-Json
$nativeAuditExit = $LASTEXITCODE
Write-NativeJson $nativeAuditPath $nativeAudit
if ($nativeAuditExit -ne 0 -or $nativeAudit.ok -ne $true) { throw 'Independent recount failed; retain it' }
```

An `ok` recount does not certify epoch precision, monitor health, authenticity
or serving capacity; it cannot override failed experiment or SLO controls.

Follow [Spec 048](specs/048-selected-model-paired-study.md): after A passes, run
[the two fixed W1 feasibility cases](../configs/kafka-selected400-feasibility-fixed.json)
once, then visit [B1](../configs/kafka-selected400-feasibility-b1.json),
[B8](../configs/kafka-selected400-feasibility-b8.json),
[B16](../configs/kafka-selected400-feasibility-b16.json) only until the first
control-eligible scalar baseline. Use a new output argument each time. SLO or a
favourable effect does not select the ladder entry. Reuse A for W4 control support;
do not rerun it as a shorter feasibility case. No formal T-dependent plan exists
until that decision is frozen; public configs add no new fitting or held-out work.

When owned work finishes, stop only this recorded project, retaining its volume:

```powershell
Invoke-NativeDocker @nativeCompose stop
```

There is no `down -v`, old-project cleanup, broker orchestration framework or
automatic promotion from preflight to a performance claim in this procedure.
