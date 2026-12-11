"""One explicitly released Linux HTTP cell using the existing fixture and k6 harness."""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

import psutil

ROOT = Path(__file__).resolve().parents[1]
OWNER_LABEL = "ctr.http-reference.owner"
SOURCE_SHA = "d2a8e2cb92d16852909ece3e329a242dafac922bde4fc16af35ac80f65a52c80"
K6_SHA = "6b68dbae8de12ae761da8722f1a182ee3ff47fe68e829b89e74a2796ded83fcb"
K6 = ROOT / "artifacts/tools/k6/v2.4.0/k6-v2.4.0-windows-amd64/k6.exe"
IMAGE = "ctr-platform-reference:py3127-uv0135"
MODEL_FILES = {"encoder.json", "xgboost.ubj", "linear.npz", "calibrator.json", "report.json"}
BASE_URL = "http://127.0.0.1:18081"
THREADS = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
MAX_LOG = 64 * 1024**2
MAX_RESOURCE = 8 * 1024**2


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, allow_nan=False) + "\n").encode()


def save(path, value):
    with Path(path).open("xb") as stream:
        stream.write(encode(value))


def append(path, value, limit=MAX_RESOURCE):
    raw = encode(value)
    require(
        (path.stat().st_size if path.exists() else 0) + len(raw) <= limit,
        "resource evidence exceeds its declared bound",
    )
    with path.open("ab") as stream:
        stream.write(raw)


def metadata(path, expected=None):
    with Path(path).open("rb") as stream:
        raw = stream.read(4 * 1024**2 + 1)
    require(len(raw) <= 4 * 1024**2, "metadata exceeds 4 MiB")
    require(
        expected is None or hashlib.sha256(raw).hexdigest() == expected,
        "metadata changed after its original seal",
    )
    value = json.loads(raw)
    require(isinstance(value, dict), "metadata must be an object")
    return value, hashlib.sha256(raw).hexdigest()


def validate_arguments(
    data,
    bundle,
    output,
    k6,
    *,
    rate=500,
    warmup=20,
    measure=60,
    max_in_flight=2,
    graceful_seconds=5,
):
    for value, low, high in (
        (rate, 1, 10000),
        (warmup, 1, 120),
        (measure, 1, 1800),
        (max_in_flight, 1, 256),
        (graceful_seconds, 1, 5),
    ):
        require(type(value) is int and low <= value <= high, "invalid bounded HTTP profile")
    paths = [Path(p).resolve() for p in (data, bundle, output, k6)]
    require(all(p.is_relative_to(ROOT.resolve()) for p in paths), "paths must stay in workspace")
    data, bundle, output, k6 = paths
    if output.exists():
        raise FileExistsError("output exists; no overwrite or retry")
    require(data.is_file() and bundle.is_dir() and k6.is_file(), "required input is unavailable")
    require(
        not output.is_relative_to(bundle)
        and not bundle.is_relative_to(output)
        and not data.is_relative_to(output),
        "output overlaps protected input",
    )
    require("," not in str(ROOT), "Docker mount source cannot contain a comma")
    return data, bundle, output, k6


def create_command(root, bundle, image_id, name, owner, *, max_in_flight=2, graceful_seconds=5):
    limits = {
        "--pull": "never",
        "--name": name,
        "--label": f"{OWNER_LABEL}={owner}",
        "--cpus": "1",
        "--cpuset-cpus": "2",
        "--memory": "2g",
        "--tmpfs": "/tmp:rw,nosuid,nodev,size=134217728",
        "--network": "bridge",
        "--publish": "127.0.0.1:18081:8000",
        "--mount": f"type=bind,source={root},target=/workspace,readonly",
        "--entrypoint": "/opt/venv/bin/python",
    }
    serve = {
        "--bundle": "/workspace/" + bundle.relative_to(root).as_posix(),
        "--host": "0.0.0.0",
        "--port": "8000",
        "--max-in-flight": str(max_in_flight),
        "--timeout-ms": "100",
        "--graceful-shutdown-seconds": str(graceful_seconds),
    }
    command = ["docker", "create", "--init", "--read-only"]
    for flag, value in limits.items():
        command.extend((flag, value))
    for key in (*THREADS, "WEB_CONCURRENCY"):
        command.extend(("--env", f"{key}=1"))
    command.extend((image_id, "-m", "ctr_platform", "serve"))
    for flag, value in serve.items():
        command.extend((flag, value))
    return [*command, "--no-access-log"]


def verify_ownership(value, image_id, name, owner, *, container_id=None):
    """Prove identity independently of the experimental resource profile."""
    require(
        value["Name"] == "/" + name
        and value["Image"] == image_id
        and value["Config"]["Labels"].get(OWNER_LABEL) == owner
        and re.fullmatch(r"[0-9a-f]{64}", value["Id"])
        and (container_id is None or value["Id"] == container_id),
        "container ownership differs",
    )


def verify_container(value, root, image_id, name, owner, *, running=True, container_id=None):
    verify_ownership(value, image_id, name, owner, container_id=container_id)
    host = value["HostConfig"]
    require(
        host["NanoCpus"] == 1_000_000_000
        and host["CpusetCpus"] == "2"
        and host["Memory"] == 2 * 1024**3
        and host["ReadonlyRootfs"] is True
        and host["NetworkMode"] == "bridge"
        and host["Privileged"] is False
        and host.get("Init") is True,
        "container resources/isolation differ",
    )
    require(
        host.get("Tmpfs", {}).get("/tmp") == "rw,nosuid,nodev,size=134217728",
        "container tmpfs differs",
    )
    mounts = value["Mounts"]
    source = str(root).replace("\\", "/").rstrip("/")
    allowed = {source.casefold()}
    if re.match(r"^[A-Za-z]:/", source):
        allowed.add(("/run/desktop/mnt/host/" + source[0].lower() + source[2:]).casefold())
    require(
        len(mounts) == 1
        and mounts[0]["Type"] == "bind"
        and mounts[0]["Destination"] == "/workspace"
        and mounts[0]["RW"] is False
        and mounts[0]["Source"].replace("\\", "/").rstrip("/").casefold() in allowed,
        "read-only workspace mount differs",
    )
    require(
        value["NetworkSettings"]["Ports"].get("8000/tcp")
        == [{"HostIp": "127.0.0.1", "HostPort": "18081"}]
        if running
        else host.get("PortBindings", {}).get("8000/tcp")
        == [{"HostIp": "127.0.0.1", "HostPort": "18081"}],
        "loopback publication differs",
    )
    require(value["State"]["Running"] is running, "container running state differs")
    if running:
        require(
            type(value["State"]["Pid"]) is int and value["State"]["Pid"] > 0,
            "container main PID is unavailable",
        )


def verify_runtime(value):
    require(
        value["cpu_max"] == "100000 100000"
        and value["memory_max"] == str(2 * 1024**3)
        and value["cpuset"] == "2"
        and value["server_allowed"] == "2"
        and value["python"] == "3.12.7",
        "actual Linux runtime/cgroups differ",
    )
    require(
        value["server_cmdline"][:4] == ["/opt/venv/bin/python", "-m", "ctr_platform", "serve"],
        "actual server command differs",
    )
    require(
        value.get("server_ppid") == 1
        and type(value.get("server_pid")) is int
        and value["server_pid"] > 1
        and value.get("server_has_epoll_fd") is True
        and value.get("probe_default_selector") == "EpollSelector",
        "actual main process/Epoll evidence is missing",
    )
    require(
        value.get("native_environment") == dict.fromkeys((*THREADS, "WEB_CONCURRENCY"), "1"),
        "actual server native environment differs",
    )


RUNTIME_PROBE = """import hashlib,json,pathlib,selectors,sys
root=pathlib.Path('/proc'); servers=[]
for p in root.iterdir():
 if p.name.isdigit():
  try:
   cmd=(p/'cmdline').read_bytes().decode().strip('\\0').split('\\0')
   if cmd[:4]==['/opt/venv/bin/python','-m','ctr_platform','serve']: servers.append((p,cmd))
  except (FileNotFoundError,PermissionError): pass
assert len(servers)==1, 'expected exactly one owned serving process'
p,cmd=servers[0]; status=dict(x.split(':',1) for x in (p/'status').read_text().splitlines() if ':' in x)
env=dict(x.split('=',1) for x in (p/'environ').read_bytes().decode().strip('\\0').split('\\0') if '=' in x)
fds=[]
for fd in (p/'fd').iterdir():
 try: fds.append(str(fd.readlink()))
 except FileNotFoundError: pass
files={}
for name in json.loads(sys.argv[1]):
 with open(name,'rb') as f: files[name]=hashlib.file_digest(f,'sha256').hexdigest()
print(json.dumps(dict(cpu_max=pathlib.Path('/sys/fs/cgroup/cpu.max').read_text().strip(),
memory_max=pathlib.Path('/sys/fs/cgroup/memory.max').read_text().strip(),
cpuset=pathlib.Path('/sys/fs/cgroup/cpuset.cpus.effective').read_text().strip(),
server_allowed=status['Cpus_allowed_list'].strip(),server_cmdline=cmd,server_pid=int(p.name),
server_ppid=int(status['PPid']),server_has_epoll_fd='anon_inode:[eventpoll]' in fds,
probe_default_selector=type(selectors.DefaultSelector()).__name__,python=sys.version.split()[0],files=files,
native_environment={k:env.get(k) for k in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','WEB_CONCURRENCY')})))
"""


def gate_summary(value, *, intended, exit_code):
    counts = value.get("counts", {})
    keys = (
        "intended",
        "started",
        "completed",
        "dropped",
        "unfinished",
        "unaccounted",
        "clock_errors",
        "semantic_valid",
        "semantic_failures",
        "transport_failures",
        "responses_503",
        "responses_504",
        "useful_timely",
    )
    errors = []
    if any(type(counts.get(k)) is not int or counts[k] < 0 for k in keys):
        return {"integrity_valid": False, "errors": ["invalid counters"], "slo_pass": None}
    if any(counts[k] != intended for k in ("intended", "started", "completed")) or any(
        counts[k] for k in ("dropped", "unfinished", "unaccounted", "clock_errors")
    ):
        errors.append("fixed full-start/no-drop/clock gate failed")
    if (
        counts["semantic_valid"] + counts["semantic_failures"] + counts["transport_failures"]
        != counts["completed"]
        or counts["semantic_failures"] != counts["responses_503"] + counts["responses_504"]
        or counts["useful_timely"] > counts["semantic_valid"]
    ):
        errors.append("response conservation/semantics failed")
    if value.get("audit_complete") is not True or value.get("audit_errors") != []:
        errors.append("HTTP harness rejects accounting")
    if exit_code not in (0, 99) or type(value.get("slo_pass")) is not bool:
        errors.append("source exit/service result invalid")
    p99 = value.get("full_client_p99_ms")
    if type(p99) not in (int, float) or not 0 <= p99 < float("inf"):
        errors.append("latency missing/invalid")
    elif value.get("slo_pass") is not (
        counts["useful_timely"] / intended >= 0.99
        and p99 <= 100
        and value.get("audit_complete") is True
    ):
        errors.append("reported SLO disagrees with observed counts/latency")
    return {"integrity_valid": not errors, "errors": errors, "slo_pass": value.get("slo_pass")}


class Docker:
    def __init__(self, output):
        self.output, self.index = output, 0

    def call(self, *args, timeout=15, combined=False):
        self.index += 1
        result = subprocess.run(
            ["docker", *args], capture_output=True, timeout=timeout, check=False
        )
        require(len(result.stdout) + len(result.stderr) <= MAX_LOG, "Docker output bound exceeded")
        save(
            self.output / f"docker-{self.index:02d}.json",
            {
                "argv": ["docker", *args],
                "exit": result.returncode,
                "stdout": result.stdout.decode("utf-8"),
                "stderr": result.stderr.decode("utf-8"),
            },
        )
        require(result.returncode == 0, "owned Docker command failed")
        payload = result.stdout + (b"\n" + result.stderr if combined else b"")
        return payload.decode("utf-8").strip()


def assess_shutdown(stopped, logs, *, server_pid=None):
    """SIGTERM exit 143 is normal only with positive lifecycle completion proof."""
    state = stopped.get("State", {}) if stopped else {}
    text = logs if isinstance(logs, str) else ""
    finished = re.findall(r"Finished server process \[(\d+)\]", text)
    pid = int(finished[0]) if len(finished) == 1 else None
    proof = {
        "exit_code": state.get("ExitCode"),
        "stopped": state.get("Running") is False,
        "oom_killed": state.get("OOMKilled"),
        "logs_after_stop": logs is not None,
        "application_shutdown_complete": "Application shutdown complete." in text,
        "server_finished": pid is not None
        and pid > 1
        and (server_pid is None or pid == server_pid),
        "finished_server_pid": pid,
        "expected_server_pid": server_pid,
        "grace_timeout_exceeded": "timeout graceful shutdown exceeded" in text.casefold(),
        "post_stop_logs_sha256": hashlib.sha256(text.encode()).hexdigest()
        if logs is not None
        else None,
    }
    proof["normal_shutdown"] = (
        proof["stopped"]
        and proof["oom_killed"] is False
        and type(proof["exit_code"]) is int
        and proof["exit_code"] in (0, 143)
        and proof["logs_after_stop"]
        and proof["application_shutdown_complete"]
        and proof["server_finished"]
        and not proof["grace_timeout_exceeded"]
    )
    return proof


def stop_container(docker, container, root, image_id, name, owner, *, server_pid=None):
    """Profile or log errors must never skip shutdown of a proven owned actor."""
    errors, stopped = [], None
    try:
        current = json.loads(docker.call("inspect", container))[0]
        verify_ownership(current, image_id, name, owner)
        require(container in (name, current["Id"]), "inspected container ID differs")
        owned_id = current["Id"]
    except Exception as problem:
        return None, ["ownership inspection: " + str(problem)], assess_shutdown(None, None)
    try:
        verify_container(current, root, image_id, name, owner, running=current["State"]["Running"])
    except Exception as problem:
        errors.append("pre-stop profile: " + str(problem))
    was_running = current.get("State", {}).get("Running")
    if was_running is False:
        errors.append("owned server exited before requested shutdown")
    try:
        if was_running is not False:
            docker.call("stop", "--time", "10", owned_id, timeout=20)
        stopped = json.loads(docker.call("inspect", owned_id))[0]
        verify_ownership(stopped, image_id, name, owner, container_id=owned_id)
        require(stopped["State"]["Running"] is False, "owned container is still running")
        try:
            verify_container(stopped, root, image_id, name, owner, running=False)
        except Exception as problem:
            errors.append("post-stop profile: " + str(problem))
    except Exception as problem:
        errors.append("shutdown: " + str(problem))
    logs = None
    try:
        logs = docker.call("logs", "--tail", "1000", owned_id, combined=True)
    except Exception as problem:
        errors.append("post-stop log capture: " + str(problem))
    proof = assess_shutdown(stopped, logs, server_pid=server_pid)
    if not proof["normal_shutdown"]:
        errors.append("shutdown lifecycle proof incomplete or abnormal")
    return stopped, errors, proof


def parse_stats_frame(raw, container):
    """Remove only observed Docker clear/home controls surrounding a JSON frame."""
    require(isinstance(raw, bytes) and len(raw) <= 8192, "stats frame exceeds bound")
    payload = raw.strip()
    controls = (b"\x1b[H", b"\x1b[J", b"\x1b[K")
    while any(payload.startswith(token) for token in controls):
        payload = payload[3:].lstrip()
    while any(payload.endswith(token) for token in controls):
        payload = payload[:-3].rstrip()
    if not payload:
        return None
    require(b"\x1b" not in payload, "unknown or embedded terminal control in stats frame")
    frame = json.loads(payload)
    require(isinstance(frame, dict), "stats frame is not an object")
    actors = [frame[key] for key in ("ID", "Container") if key in frame]
    require(
        actors
        and all(
            isinstance(actor, str) and len(actor) >= 12 and container.startswith(actor)
            for actor in actors
        )
        and all(
            isinstance(frame.get(key), str) and frame[key]
            for key in ("CPUPerc", "MemUsage", "PIDs")
        ),
        "Docker stats actor/fields differ",
    )
    return frame


class Stats:
    """One owned streaming observer; no per-second process inside the CPU quota."""

    def __init__(self, output, container):
        self.output, self.container, self.latest, self.error = output, container, None, None
        self.lock = threading.Lock()
        self.stderr = (output / "stats.stderr.log").open("xb")
        self.process = subprocess.Popen(
            ["docker", "stats", "--format", "{{json .}}", container],
            stdout=subprocess.PIPE,
            stderr=self.stderr,
        )
        try:
            self.identity = {
                "pid": self.process.pid,
                "created": psutil.Process(self.process.pid).create_time(),
            }
        except Exception:
            self.process.kill()
            self.process.wait(timeout=5)
            self.stderr.close()
            raise
        self.thread = threading.Thread(target=self._read, name="docker-stats", daemon=True)
        self.thread.start()

    def _read(self):
        line = b""
        try:
            with (self.output / "stats.stdout.bin").open("xb") as raw_stream:
                while line := self.process.stdout.readline(8193):
                    require(
                        raw_stream.tell() + len(line) <= MAX_RESOURCE, "raw stats bound exceeded"
                    )
                    raw_stream.write(line)
                    raw_stream.flush()
                    frame = parse_stats_frame(line, self.container)
                    if frame is not None:
                        row = {
                            "qpc_ns": time.perf_counter_ns(),
                            "utc_ns": time.time_ns(),
                            "stats": frame,
                        }
                        append(self.output / "container-resources.jsonl", row)
                        with self.lock:
                            self.latest = row
        except Exception as error:
            self.error = f"{type(error).__name__}: {error}"
            try:
                save(
                    self.output / "stats-error.json",
                    {
                        "exception_type": type(error).__name__,
                        "error": str(error)[:2048],
                        "bad_line_hex": line[:8193].hex(),
                    },
                )
            except Exception as report_error:
                self.error += f"; error receipt failed: {type(report_error).__name__}"

    def sample(self):
        with self.lock:
            row = self.latest
        require(
            self.error is None and self.process.poll() is None,
            "stats observer failed: " + (self.error or f"actor exit={self.process.poll()}"),
        )
        require(
            row is not None and 0 <= (time.perf_counter_ns() - row["qpc_ns"]) / 1e9 <= 3,
            "container stats missing/stale",
        )
        return row

    def close(self):
        was_live = self.process.poll() is None
        if self.process.poll() is None:
            self.process.terminate()  # The retained exact Popen handle, not a name/PID lookup.
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
        self.thread.join(timeout=2)
        self.stderr.close()
        require(not self.thread.is_alive(), "stats reader did not close")
        self.process.stdout.close()
        save(
            self.output / "stats-stop.json",
            {**self.identity, "reader_closed": True, "returncode": self.process.returncode},
        )
        require(
            was_live and self.error is None, "stats observer ended or failed before requested close"
        )


def close_source(handle, identity):
    forced = handle.poll() is None
    if forced:
        handle.kill()  # Exact owned Popen handle; never kill an unverified reusable PID.
    handle.wait(timeout=5)
    return {
        "identity": identity,
        "forced": forced,
        "returncode": handle.returncode,
        "reaped": handle.poll() is not None,
    }


def _prepare(data, bundle, output, **profile):
    path = ROOT / "scripts/prepare-http-load.py"
    spec = importlib.util.spec_from_file_location("linux_http_prepare", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.prepare(data, bundle, output / "http", rows=64, base_url=BASE_URL, **profile)


def _health(expected_id, max_in_flight):
    opener = build_opener(ProxyHandler({}))
    with opener.open(BASE_URL + "/health", timeout=1) as response:
        value = json.load(response)
    require(
        value == {"status": "ready", "bundle_id": expected_id, "max_in_flight": max_in_flight},
        "health model/configuration differs",
    )
    return value


def verify_prepared(plan, expected_id, *, rate, warmup, measure):
    expected = dict(
        format_version=1,
        endpoint="/predict",
        base_url=BASE_URL,
        rate=rate,
        warmup_seconds=warmup,
        measure_seconds=measure,
        deadline_ms=100,
        request_timeout_ms=100,
        grace_seconds=1,
        preallocated_vus=256,
        max_vus=512,
        fixture_rows=64,
        candidate_count=1,
        bundle_id=expected_id,
        source_sha256=SOURCE_SHA,
    )
    require(
        all(
            type(plan.get(key)) is type(value) and plan[key] == value
            for key, value in expected.items()
        ),
        "prepared HTTP profile/model/source differs",
    )
    require(
        Path(plan["script_path"]).resolve() == ROOT / "scripts/http-load.js"
        and plan["script_sha256"] == digest(ROOT / "scripts/http-load.js"),
        "prepared HTTP script differs",
    )


def _load(k6, plan_path, output, stats, warmup, measure):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("K6_")}
    environment.update(
        HTTP_PLAN=str(plan_path),
        HTTP_SUMMARY=str(output / "http/http-summary.json"),
        GOMAXPROCS="1",
        NO_PROXY="127.0.0.1,localhost",
    )
    source, identity, closure = None, None, None
    with (
        (output / "source.stdout.log").open("xb") as stdout,
        (output / "source.stderr.log").open("xb") as stderr,
    ):
        try:
            begun = time.monotonic()
            source = subprocess.Popen(
                [str(k6), "run", "--quiet", str(ROOT / "scripts/http-load.js")],
                env=environment,
                cwd=ROOT,
                stdout=stdout,
                stderr=stderr,
            )
            actual = psutil.Process(source.pid)
            identity = {"pid": source.pid, "created": actual.create_time()}
            require(0 in actual.cpu_affinity(), "source CPU0 outside inherited allowance")
            actual.cpu_affinity([0])
            assigned_mask, assignment_elapsed = actual.cpu_affinity(), time.monotonic() - begun
            require(
                assigned_mask == [0] and assignment_elapsed < warmup,
                "source placement not established before measurement",
            )
            save(
                output / "source-start.json",
                {
                    **identity,
                    "actual_affinity": assigned_mask,
                    "assignment_elapsed_seconds": assignment_elapsed,
                },
            )
            next_sample, previous = begun, None
            while source.poll() is None:
                now = time.monotonic()
                require(
                    now - begun <= warmup + measure + 30, "source observation deadline exceeded"
                )
                require(
                    all(p.stat().st_size <= MAX_LOG for p in output.glob("*.log")),
                    "source log bound exceeded",
                )
                if now >= next_sample:
                    require(previous is None or now - previous <= 2, "resource observation gap")
                    try:
                        parent = psutil.Process()
                        require(parent.cpu_affinity() == [0, 2], "parent placement changed")
                        affinity = actual.cpu_affinity()
                        require(
                            actual.create_time() == identity["created"] and affinity == [0],
                            "source identity/placement changed",
                        )
                        cpu = actual.cpu_times()
                        row = {
                            "qpc_ns": time.perf_counter_ns(),
                            "utc_ns": time.time_ns(),
                            "parent": {
                                "pid": parent.pid,
                                "created": parent.create_time(),
                                "affinity": parent.cpu_affinity(),
                            },
                            "source": {
                                **identity,
                                "actual_affinity": affinity,
                                "cpu_seconds": cpu.user + cpu.system,
                                "rss_bytes": actual.memory_info().rss,
                            },
                            "container": stats.sample(),
                        }
                        append(output / "resources.jsonl", row)
                    except psutil.NoSuchProcess:
                        require(source.poll() is not None, "source disappeared without exit")
                        break
                    previous, next_sample = now, next_sample + 1
                time.sleep(0.05)
        finally:
            if source is not None:
                closure = close_source(source, identity)
                save(output / "source-stop.json", closure)
    return closure


def run_cell(
    data,
    bundle,
    output,
    *,
    k6=K6,
    image=IMAGE,
    rate=500,
    warmup=20,
    measure=60,
    max_in_flight=2,
    graceful_seconds=5,
):
    data, bundle, output, k6 = validate_arguments(
        data,
        bundle,
        output,
        k6,
        rate=rate,
        warmup=warmup,
        measure=measure,
        max_in_flight=max_in_flight,
        graceful_seconds=graceful_seconds,
    )
    require(
        all(os.environ.get(k) == "1" for k in THREADS),
        "native environment must be one before imports",
    )
    require(digest(data) == SOURCE_SHA and digest(k6) == K6_SHA, "historical source/k6 SHA differs")
    manifest, manifest_sha = metadata(bundle / "manifest.json")
    require(set(manifest["files"]) == MODEL_FILES, "model file inventory differs")
    expected_id = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    files = {
        bundle / "manifest.json": manifest_sha,
        **{bundle / p: h for p, h in manifest["files"].items()},
    }
    core_files = set((ROOT / "ctr_platform").glob("*.py"))
    for path in [
        *core_files,
        ROOT / "pyproject.toml",
        ROOT / "uv.lock",
        ROOT / "scripts/http-load.js",
        ROOT / "scripts/prepare-http-load.py",
        Path(__file__),
    ]:
        files[path.resolve()] = digest(path)
    require(all(digest(p) == h for p, h in files.items()), "initial input hash differs")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 18081))
    output.mkdir(parents=True)
    docker = Docker(output)
    owner, name = uuid4().hex, "ctr-http-" + uuid4().hex[:12]
    original = psutil.Process().cpu_affinity()
    created = False
    container_id, image_id, stats, error, gate, stopped = None, None, None, None, None, None
    summary_sha, seals_sha, restored, server_pid, shutdown_proof = None, None, False, None, None
    cleanup_errors = []
    try:
        require({0, 2} <= set(original), "parent CPU pair outside inherited allowance")
        psutil.Process().cpu_affinity([0, 2])
        require(psutil.Process().cpu_affinity() == [0, 2], "parent placement did not retain")
        image_info = json.loads(docker.call("image", "inspect", image))[0]
        image_id = image_info["Id"]
        require(
            re.fullmatch(r"sha256:[0-9a-f]{64}", image_id)
            and image_info["Os"] == "linux"
            and image_info["Architecture"] == "amd64",
            "local immutable Linux image required",
        )
        plan_path = _prepare(
            data, bundle, output, rate=rate, warmup_seconds=warmup, measure_seconds=measure
        )
        plan, plan_sha = metadata(plan_path)
        verify_prepared(plan, expected_id, rate=rate, warmup=warmup, measure=measure)
        require(
            Path(plan["fixture_path"]).resolve() == output / "http/fixture.json",
            "prepared fixture escapes its output",
        )
        files[plan_path] = plan_sha
        files[Path(plan["fixture_path"])] = plan["fixture_sha256"]
        save(
            output / "input-seals.json",
            {p.relative_to(ROOT).as_posix(): h for p, h in files.items()},
        )
        seals_sha = digest(output / "input-seals.json")
        files[output / "input-seals.json"] = seals_sha
        command = create_command(
            ROOT,
            bundle,
            image_id,
            name,
            owner,
            max_in_flight=max_in_flight,
            graceful_seconds=graceful_seconds,
        )
        save(
            output / "operator-plan.json",
            dict(
                image_id=image_id,
                name=name,
                owner=owner,
                profile=dict(
                    rate=rate,
                    warmup=warmup,
                    measure=measure,
                    max_in_flight=max_in_flight,
                    graceful_seconds=graceful_seconds,
                ),
                command=command,
                input_seals_sha256=seals_sha,
                original_affinity=original,
                source_environment={"GOMAXPROCS": "1", **dict.fromkeys(THREADS, "1")},
            ),
        )
        files[output / "operator-plan.json"] = digest(output / "operator-plan.json")
        created = True  # A partial create still needs inspection by its unique owned name.
        container_id = docker.call(*command[1:])
        require(re.fullmatch(r"[0-9a-f]{64}", container_id), "container ID missing")
        startup_deadline = time.monotonic() + 30
        docker.call("start", container_id)
        inspected = json.loads(docker.call("inspect", container_id))[0]
        verify_container(inspected, ROOT, image_id, name, owner, container_id=container_id)
        while True:
            try:
                health = _health(expected_id, max_in_flight)
                break
            except OSError:
                require(
                    time.monotonic() < startup_deadline, "Linux server startup deadline exceeded"
                )
                time.sleep(0.1)
        save(output / "health.json", health)
        linux_files = {
            "/workspace/" + p.relative_to(ROOT).as_posix(): h
            for p, h in files.items()
            if p.is_relative_to(bundle) or p.is_relative_to(ROOT / "ctr_platform")
        }
        proof = json.loads(
            docker.call(
                "exec",
                container_id,
                "/opt/venv/bin/python",
                "-c",
                RUNTIME_PROBE,
                json.dumps(list(linux_files)),
            )
        )
        verify_runtime(proof)
        require(
            proof["server_cmdline"]
            == ["/opt/venv/bin/python", *command[command.index(image_id) + 1 :]],
            "actual server arguments differ from declared deployment",
        )
        require(proof["files"] == linux_files, "actual bound source/model bytes differ")
        save(output / "runtime.json", proof)
        server_pid = proof["server_pid"]
        require(time.monotonic() < startup_deadline, "Linux server startup deadline exceeded")
        stats = Stats(output, container_id)
        until = time.monotonic() + 10
        while stats.latest is None and stats.error is None:
            require(time.monotonic() < until, "initial Docker stats deadline exceeded")
            time.sleep(0.05)
        stats.sample()
        source = _load(k6, plan_path, output, stats, warmup, measure)
        value, summary_sha = metadata(output / "http/http-summary.json")
        files[output / "http/http-summary.json"] = summary_sha
        require(value["metadata"]["plan_sha256"] == plan_sha, "summary run-plan binding differs")
        gate = gate_summary(value, intended=rate * measure, exit_code=source["returncode"])
        require(
            not source["forced"] and gate["integrity_valid"],
            "source/accounting/interface integrity failed",
        )
    except BaseException as problem:
        error = {"type": type(problem).__name__, "error": str(problem)[:2048]}
    finally:
        if stats is not None:
            try:
                stats.close()
            except Exception as problem:
                cleanup_errors.append("stats: " + str(problem))
        if created:
            stopped, failures, shutdown_proof = stop_container(
                docker, container_id or name, ROOT, image_id, name, owner, server_pid=server_pid
            )
            cleanup_errors.extend(failures)
            if stopped is not None:
                save(output / "container-stop.json", stopped)
        try:
            psutil.Process().cpu_affinity(original)
            require(
                psutil.Process().cpu_affinity() == original, "original parent mask did not restore"
            )
            restored = True
        except Exception as problem:
            cleanup_errors.append("restoration: " + str(problem))
        try:
            require(
                all(digest(p) == h for p, h in files.items()) and digest(data) == SOURCE_SHA,
                "sealed inputs changed",
            )
            require(
                core_files == set((ROOT / "ctr_platform").glob("*.py")),
                "core source inventory changed",
            )
        except Exception as problem:
            cleanup_errors.append("input recheck: " + str(problem))
    result = {
        "integrity_valid": error is None and not cleanup_errors,
        "error": error,
        "cleanup_errors": cleanup_errors,
        "gates": gate,
        "container_id": container_id,
        "image_id": image_id,
        "container_retained": stopped is not None and stopped["State"]["Running"] is False,
        "parent_affinity_restored": restored,
        "input_seals_sha256": seals_sha,
        "summary_sha256": summary_sha,
        "shutdown_proof": shutdown_proof,
        "source_sha256": SOURCE_SHA,
        "scope": "separate Linux deployment cell; not Windows repair, maximum capacity or causal isolation",
    }
    save(output / "result.json", result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    for name in ("data", "bundle", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--k6", type=Path, default=K6)
    parser.add_argument("--image", default=IMAGE)
    for name, default in (
        ("rate", 500),
        ("warmup", 20),
        ("measure", 60),
        ("max-in-flight", 2),
        ("graceful-shutdown-seconds", 5),
    ):
        parser.add_argument("--" + name, type=int, default=default)
    args = parser.parse_args(argv)
    options = dict(
        rate=args.rate,
        warmup=args.warmup,
        measure=args.measure,
        max_in_flight=args.max_in_flight,
        graceful_seconds=args.graceful_shutdown_seconds,
    )
    validate_arguments(args.data, args.bundle, args.output, args.k6, **options)
    if not args.run:
        print(json.dumps({"arguments_valid": True, "workloads_started": False}))
        return 0
    result = run_cell(args.data, args.bundle, args.output, k6=args.k6, image=args.image, **options)
    print(json.dumps(result))
    return 0 if result["integrity_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
