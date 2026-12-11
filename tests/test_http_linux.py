"""Linux reference controls with fakes; these are not serving measurements."""

import importlib.util
import io
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("http_linux", ROOT / "scripts/run-http-linux.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)

# Exact first line captured from the six-second sleep-only Docker observation.
OBSERVED_ID = "9a53186cf4949e54be151bf18d9d04216506085a35333dffc85ea16b607d83c5"
OBSERVED_STATS = (
    b'\x1b[H{"BlockIO":"8.19kB / 0B","CPUPerc":"0.00%","Container":"'
    + OBSERVED_ID.encode()
    + b'","ID":"9a53186cf494","MemPerc":"2.40%","MemUsage":"6.133MiB / 256MiB",'
    b'"Name":"ctr-stats-diagnosis-123d09bd202b","NetIO":"0B / 0B","PIDs":"1"}\x1b[K\n'
)
NORMAL_STOP_LOGS = (
    "INFO:     Shutting down\nINFO:     Waiting for application shutdown.\n"
    "INFO:     Application shutdown complete.\nINFO:     Finished server process [7]\n"
)


def inspection(root):
    return {
        "Id": "b" * 64,
        "Name": "/owned",
        "Image": "sha256:" + "a" * 64,
        "Config": {"Labels": {runner.OWNER_LABEL: "token"}},
        "HostConfig": {
            "NanoCpus": 1_000_000_000,
            "CpusetCpus": "2",
            "Memory": 2 * 1024**3,
            "ReadonlyRootfs": True,
            "NetworkMode": "bridge",
            "Privileged": False,
            "Init": True,
            "PortBindings": {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "18081"}]},
            "Tmpfs": {"/tmp": "rw,nosuid,nodev,size=134217728"},
        },
        "Mounts": [{"Type": "bind", "Source": str(root), "Destination": "/workspace", "RW": False}],
        "NetworkSettings": {"Ports": {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "18081"}]}},
        "State": {"Running": True, "Pid": 71, "ExitCode": 0, "OOMKilled": False},
    }


def summary():
    return {
        "counts": dict(
            intended=10,
            started=10,
            completed=10,
            dropped=0,
            unfinished=0,
            unaccounted=0,
            clock_errors=0,
            semantic_valid=10,
            semantic_failures=0,
            transport_failures=0,
            responses_503=0,
            responses_504=0,
            useful_timely=10,
        ),
        "full_client_p99_ms": 3.5,
        "audit_complete": True,
        "audit_errors": [],
        "slo_pass": True,
    }


class LinuxHttpContractTests(unittest.TestCase):
    def test_actual_sigterm_shutdown_requires_post_stop_lifecycle_logs(self):
        current = inspection(ROOT)
        stopped = json.loads(json.dumps(current))
        stopped["State"].update(Running=False, ExitCode=143)
        stopped["NetworkSettings"]["Ports"] = {}
        state = {"stopped": False}

        def command(*args, **_kwargs):
            if args[0] == "inspect":
                return json.dumps([stopped if state["stopped"] else current])
            if args[0] == "stop":
                state["stopped"] = True
            if args[0] == "logs":
                return NORMAL_STOP_LOGS if state["stopped"] else "server still running"
            return ""

        docker = Mock()
        docker.call.side_effect = command
        outcome = runner.stop_container(
            docker, "b" * 64, ROOT, "sha256:" + "a" * 64, "owned", "token"
        )
        self.assertEqual(outcome[1], [])
        self.assertTrue(outcome[2]["normal_shutdown"])
        self.assertEqual(outcome[2]["exit_code"], 143)

    def test_structured_command_pins_local_image_and_has_no_global_operations(self):
        command = runner.create_command(
            ROOT,
            ROOT / "artifacts/model",
            "sha256:" + "a" * 64,
            "owned",
            "token",
            max_in_flight=8,
            graceful_seconds=5,
        )
        self.assertEqual(command[:2], ["docker", "create"])
        for flag, value in (
            ("--cpus", "1"),
            ("--cpuset-cpus", "2"),
            ("--memory", "2g"),
            ("--publish", "127.0.0.1:18081:8000"),
            ("--network", "bridge"),
            ("--entrypoint", "/opt/venv/bin/python"),
            ("--pull", "never"),
            ("--max-in-flight", "8"),
            ("--graceful-shutdown-seconds", "5"),
        ):
            self.assertEqual(command[command.index(flag) + 1], value)
        self.assertIn("--read-only", command)
        self.assertIn("--no-access-log", command)
        self.assertNotIn("--rm", command)
        self.assertNotIn("--privileged", command)
        self.assertIn("sha256:" + "a" * 64, command)

    def test_actual_container_identity_resources_and_mount_are_required(self):
        expected = inspection(ROOT)
        runner.verify_container(expected, ROOT, "sha256:" + "a" * 64, "owned", "token")
        mutations = (
            lambda c: c.update(Image="other"),
            lambda c: c["Config"]["Labels"].update({runner.OWNER_LABEL: "foreign"}),
            lambda c: c["HostConfig"].update(NanoCpus=2_000_000_000),
            lambda c: c["HostConfig"].update(CpusetCpus="1"),
            lambda c: c["HostConfig"].update(ReadonlyRootfs=False),
            lambda c: c["Mounts"][0].update(RW=True),
            lambda c: c["HostConfig"].update(Privileged=True),
            lambda c: c["NetworkSettings"]["Ports"]["8000/tcp"][0].update(HostIp="0.0.0.0"),
        )
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                value = json.loads(json.dumps(expected))
                mutate(value)
                with self.assertRaises(ValueError):
                    runner.verify_container(value, ROOT, "sha256:" + "a" * 64, "owned", "token")

    def test_cgroups_and_actual_main_process_are_not_inferred_from_flags(self):
        proof = dict(
            cpu_max="100000 100000",
            memory_max=str(2 * 1024**3),
            cpuset="2",
            server_cmdline=["/opt/venv/bin/python", "-m", "ctr_platform", "serve"],
            server_allowed="2",
            python="3.12.7",
            server_ppid=1,
            server_pid=7,
            server_has_epoll_fd=True,
            probe_default_selector="EpollSelector",
            native_environment=dict.fromkeys((*runner.THREADS, "WEB_CONCURRENCY"), "1"),
        )
        runner.verify_runtime(proof)
        for key, value in (
            ("cpu_max", "max 100000"),
            ("cpuset", "1-2"),
            ("server_allowed", "0-3"),
            ("memory_max", "max"),
            ("python", "3.13.0"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                runner.verify_runtime({**proof, key: value})

    def test_summary_keeps_service_misses_separate_from_integrity(self):
        value = summary()
        value["counts"].update(
            semantic_valid=9, semantic_failures=1, responses_503=1, useful_timely=9
        )
        value["slo_pass"] = False
        result = runner.gate_summary(value, intended=10, exit_code=99)
        self.assertTrue(result["integrity_valid"])
        self.assertFalse(result["slo_pass"])

    def test_source_drop_clock_wrong_response_and_unfinished_work_fail_integrity(self):
        for key in ("dropped", "clock_errors", "unaccounted", "unfinished", "semantic_failures"):
            value = summary()
            value["counts"][key] = 1
            with self.subTest(key=key):
                self.assertFalse(
                    runner.gate_summary(value, intended=10, exit_code=0)["integrity_valid"]
                )

    def test_profile_and_paths_are_bounded_before_output_creation(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, bundle, k6 = root / "old.jsonl", root / "bundle", root / "k6.exe"
            data.write_bytes(b"data")
            bundle.mkdir()
            k6.write_bytes(b"k6")
            with patch.object(runner, "ROOT", root):
                for kwargs in (
                    {"rate": True},
                    {"max_in_flight": 0},
                    {"warmup": 0},
                    {"graceful_seconds": 6},
                ):
                    with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                        runner.validate_arguments(data, bundle, root / "new", k6, **kwargs)
                with self.assertRaises(ValueError):
                    runner.validate_arguments(data, bundle, bundle / "inside", k6)
                with self.assertRaises(FileExistsError):
                    runner.validate_arguments(data, bundle, bundle, k6)
            self.assertFalse((root / "new").exists())

    def test_stale_source_identity_is_not_killed_via_reused_pid(self):
        handle = Mock()
        handle.poll.return_value = None
        process = Mock()
        process.create_time.return_value = 20
        with patch.object(runner.psutil, "Process", return_value=process):
            result = runner.close_source(handle, {"pid": 4, "created": 10})
        # The Popen handle remains an owned OS handle, unlike a reusable PID.
        handle.kill.assert_called_once()
        handle.wait.assert_called_once()
        process.kill.assert_not_called()
        self.assertTrue(result["forced"])

    def test_failed_log_capture_does_not_skip_owned_container_stop(self):
        current = inspection(ROOT)
        stopped = json.loads(json.dumps(current))
        stopped["State"]["Running"] = False
        stopped["NetworkSettings"]["Ports"] = {}
        docker = Mock()
        docker.call.side_effect = [
            json.dumps([current]),
            "owned",
            json.dumps([stopped]),
            RuntimeError("capture failed"),
        ]
        receipt, errors, proof = runner.stop_container(
            docker, "b" * 64, ROOT, "sha256:" + "a" * 64, "owned", "token"
        )
        self.assertFalse(receipt["State"]["Running"])
        self.assertIn("post-stop log capture: capture failed", errors)
        self.assertFalse(proof["normal_shutdown"])
        self.assertIn(
            unittest.mock.call("stop", "--time", "10", "b" * 64, timeout=20),
            docker.call.call_args_list,
        )

    def test_foreign_container_is_never_stopped(self):
        for mismatch in ("label", "name", "image", "id"):
            with self.subTest(mismatch=mismatch):
                foreign = inspection(ROOT)
                if mismatch == "label":
                    foreign["Config"]["Labels"][runner.OWNER_LABEL] = "foreign"
                else:
                    foreign[{"name": "Name", "image": "Image", "id": "Id"}[mismatch]] = {
                        "name": "/foreign",
                        "image": "sha256:" + "f" * 64,
                        "id": "c" * 64,
                    }[mismatch]
                docker = Mock()
                docker.call.return_value = json.dumps([foreign])
                receipt, errors, _proof = runner.stop_container(
                    docker, "b" * 64, ROOT, "sha256:" + "a" * 64, "owned", "token"
                )
                self.assertIsNone(receipt)
                self.assertTrue(errors)
                self.assertEqual(docker.call.call_count, 1)

    def test_owned_wrong_profile_still_stops_and_retains_failed_profile(self):
        current = inspection(ROOT)
        current["HostConfig"]["NanoCpus"] = 2_000_000_000
        stopped = json.loads(json.dumps(current))
        stopped["State"]["Running"] = False
        stopped["NetworkSettings"]["Ports"] = {}
        docker = Mock()
        docker.call.side_effect = [
            json.dumps([current]),
            "owned",
            json.dumps([stopped]),
            NORMAL_STOP_LOGS,
        ]
        receipt, errors, _proof = runner.stop_container(
            docker, "b" * 64, ROOT, "sha256:" + "a" * 64, "owned", "token"
        )
        self.assertIn(
            unittest.mock.call("stop", "--time", "10", "b" * 64, timeout=20),
            docker.call.call_args_list,
        )
        self.assertIsNotNone(receipt)
        self.assertFalse(receipt["State"]["Running"])
        self.assertTrue(any("profile" in error for error in errors))

    def test_check_only_never_invokes_docker_fixture_or_workload(self):
        with patch.object(runner, "validate_arguments"), patch.object(runner, "run_cell") as run:
            self.assertEqual(runner.main(["--data", "d", "--bundle", "b", "--output", "o"]), 0)
        run.assert_not_called()

    def test_reported_success_cannot_override_observed_deadline_failure(self):
        value = summary()
        value["full_client_p99_ms"] = 110
        self.assertFalse(runner.gate_summary(value, intended=10, exit_code=0)["integrity_valid"])


class LinuxHttpLifecycleTests(unittest.TestCase):
    def run_fake_cell(self, *, fail_at=None):
        import hashlib

        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        (root / "scripts").mkdir()
        (root / "ctr_platform").mkdir()
        for name in (
            "pyproject.toml",
            "uv.lock",
            "scripts/http-load.js",
            "scripts/prepare-http-load.py",
            "scripts/run-http-linux.py",
        ):
            (root / name).write_bytes(b"source")
        data, k6, bundle, output = (
            root / "old.jsonl",
            root / "k6.exe",
            root / "bundle",
            root / "run",
        )
        data.write_bytes(b"historical")
        k6.write_bytes(b"binary")
        bundle.mkdir()
        files = {}
        for name in runner.MODEL_FILES:
            (bundle / name).write_bytes(name.encode())
            files[name] = runner.digest(bundle / name)
        manifest = {"files": files}
        (bundle / "manifest.json").write_bytes(json.dumps(manifest).encode())
        bundle_id = hashlib.sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.calls, self.health_ready, self.stopped = [], False, False
        state = inspection(root)
        state["Id"] = "b" * 64
        image_id = state["Image"]

        def docker_call(*args, **kwargs):
            self.calls.append(args)
            if args[:2] == ("image", "inspect"):
                return json.dumps([dict(Id=image_id, Os="linux", Architecture="amd64")])
            if args[0] == "create":
                state["Name"] = "/" + args[args.index("--name") + 1]
                state["Config"]["Labels"][runner.OWNER_LABEL] = args[
                    args.index("--label") + 1
                ].split("=", 1)[1]
                state["argv"] = ["/opt/venv/bin/python", *args[args.index(image_id) + 1 :]]
                if fail_at == "profile":
                    state["HostConfig"]["NanoCpus"] = 2_000_000_000
                if fail_at == "create":
                    raise RuntimeError("injected create failure")
                return "b" * 64
            if args[0] == "inspect":
                return json.dumps([state])
            if args[0] == "exec":
                self.assertTrue(self.health_ready, "actual Epoll probe must follow readiness")
                if fail_at == "proof":
                    raise RuntimeError("injected proof failure")
                paths = json.loads(args[-1])
                return json.dumps(
                    dict(
                        cpu_max="100000 100000",
                        memory_max=str(2 * 1024**3),
                        cpuset="2",
                        server_allowed="2",
                        python="3.12.7",
                        server_ppid=1,
                        server_pid=7,
                        server_has_epoll_fd=True,
                        probe_default_selector="EpollSelector",
                        native_environment=dict.fromkeys((*runner.THREADS, "WEB_CONCURRENCY"), "1"),
                        server_cmdline=state["argv"],
                        files={
                            p: runner.digest(root / p.removeprefix("/workspace/")) for p in paths
                        },
                    )
                )
            if args[0] == "stop":
                self.stopped = True
                state["State"]["Running"] = False
                state["NetworkSettings"]["Ports"] = {}
            if args[0] == "logs":
                return NORMAL_STOP_LOGS if self.stopped else "server still running"
            return ""

        docker = Mock()
        docker.call.side_effect = docker_call

        def prepare(_data, _bundle, out, **kwargs):
            (out / "http").mkdir()
            fixture = out / "http/fixture.json"
            fixture.write_bytes(b"[]")
            path = out / "http/run-plan.json"
            runner.save(
                path,
                dict(
                    bundle_id=bundle_id,
                    source_sha256=runner.digest(data),
                    fixture_path=str(fixture),
                    fixture_sha256=runner.digest(fixture),
                    script_path=str(root / "scripts/http-load.js"),
                    script_sha256=runner.digest(root / "scripts/http-load.js"),
                    format_version=1,
                    endpoint="/predict",
                    base_url=runner.BASE_URL,
                    rate=kwargs["rate"],
                    warmup_seconds=kwargs["warmup_seconds"],
                    measure_seconds=kwargs["measure_seconds"],
                    deadline_ms=100,
                    request_timeout_ms=100,
                    grace_seconds=1,
                    preallocated_vus=256,
                    max_vus=512,
                    fixture_rows=64,
                    candidate_count=1,
                ),
            )
            return path

        def health(*_args):
            self.health_ready = True
            return {"status": "ready"}

        def load(_k6, plan, out, *_args):
            if fail_at == "load":
                raise RuntimeError("injected load failure")
            if fail_at == "source_added":
                (root / "ctr_platform/new_source.py").write_bytes(b"source drift")
            value = summary()
            value["metadata"] = {"plan_sha256": runner.digest(plan)}
            runner.save(out / "http/http-summary.json", value)
            return {"forced": False, "returncode": 0}

        parent = Mock()
        mask = [0, 1, 2, 3]

        def affinity(value=None):
            nonlocal mask
            if value is not None:
                mask = value
            return mask

        parent.cpu_affinity.side_effect = affinity
        stats = Mock(latest={"sample": 1}, error=None)
        with (
            patch.multiple(
                runner,
                ROOT=root,
                __file__=str(root / "scripts/run-http-linux.py"),
                SOURCE_SHA=runner.digest(data),
                K6_SHA=runner.digest(k6),
            ),
            patch.object(runner, "Docker", return_value=docker),
            patch.object(runner, "_prepare", side_effect=prepare),
            patch.object(runner, "_health", side_effect=health),
            patch.object(runner, "_load", side_effect=load),
            patch.object(runner, "Stats", return_value=stats),
            patch.object(runner.psutil, "Process", return_value=parent),
            patch.dict(runner.os.environ, dict.fromkeys(runner.THREADS, "1")),
            patch.object(runner.socket, "socket"),
        ):
            result = runner.run_cell(data, bundle, output, k6=k6, rate=5, warmup=2, measure=2)
        self.assertEqual(mask, [0, 1, 2, 3])
        self.assertTrue(self.stopped, result)
        self.assertFalse(state["State"]["Running"])
        return result, stats

    def test_normal_cell_proves_health_before_epoll_and_restores_parent(self):
        result, stats = self.run_fake_cell()
        self.assertTrue(result["integrity_valid"])
        self.assertTrue(result["container_retained"])
        stats.close.assert_called_once()

    def test_lifecycle_fixture_handles_noncanonical_temporary_directory_names(self):
        # Windows hosted runners may expose an 8.3 temp alias. A portable
        # dot-dot alias reproduces the same resolved-input/lexical-root mismatch.
        with TemporaryDirectory() as directory:
            alias = Path(directory) / "alias"
            alias.mkdir()
            temporary = Mock()
            temporary.name = str(alias / "..")
            with patch(f"{__name__}.TemporaryDirectory", return_value=temporary):
                result, _stats = self.run_fake_cell()
            self.assertTrue(result["integrity_valid"], result)

    def test_partial_start_failure_and_load_failure_both_stop_owned_container(self):
        for phase in ("create", "proof", "load"):
            with self.subTest(phase=phase):
                result, _stats = self.run_fake_cell(fail_at=phase)
                self.assertFalse(result["integrity_valid"])
                self.assertIn("injected", result["error"]["error"])

    def test_added_source_file_invalidates_receipt_without_skipping_cleanup(self):
        result, _stats = self.run_fake_cell(fail_at="source_added")
        self.assertFalse(result["integrity_valid"])
        self.assertIn("core source inventory changed", str(result["cleanup_errors"]))

    def test_bad_startup_profile_is_closed_without_becoming_a_success(self):
        result, _stats = self.run_fake_cell(fail_at="profile")
        self.assertFalse(result["integrity_valid"])
        self.assertTrue(result["container_retained"])
        self.assertIn("resources/isolation differ", result["error"]["error"])
        self.assertTrue(any("pre-stop profile" in e for e in result["cleanup_errors"]))
        self.assertTrue(any("post-stop profile" in e for e in result["cleanup_errors"]))


class DockerStatsFramingTests(unittest.TestCase):
    def test_observed_docker_terminal_framing_and_control_only_lines(self):
        frame = runner.parse_stats_frame(OBSERVED_STATS, OBSERVED_ID)
        self.assertEqual(frame["ID"], OBSERVED_ID[:12])
        self.assertIsNone(runner.parse_stats_frame(b"\x1b[K\n", OBSERVED_ID))
        self.assertIsNone(runner.parse_stats_frame(b"\x1b[J\x1b[H \n", OBSERVED_ID))

    def test_unknown_control_nonjson_or_wrong_actor_is_never_stripped_into_validity(self):
        for raw in (
            b"\x1b[31m" + OBSERVED_STATS,
            b"not JSON\n",
            OBSERVED_STATS.replace(OBSERVED_ID.encode(), b"c" * 64),
        ):
            with self.subTest(raw=raw[:20]), self.assertRaises(ValueError):
                runner.parse_stats_frame(raw, OBSERVED_ID)

    def test_reader_retains_exact_bytes_and_error_diagnostics(self):
        for raw, valid in ((OBSERVED_STATS + b"\x1b[K\n", True), (b"not JSON\n", False)):
            with self.subTest(valid=valid), TemporaryDirectory() as temporary:
                observer = object.__new__(runner.Stats)
                observer.output, observer.container = Path(temporary), OBSERVED_ID
                observer.latest, observer.error, observer.lock = None, None, threading.Lock()
                observer.process = Mock(stdout=io.BytesIO(raw))
                observer._read()
                self.assertEqual((observer.output / "stats.stdout.bin").read_bytes(), raw)
                if valid:
                    self.assertIsNone(observer.error)
                    self.assertIsNotNone(observer.latest)
                else:
                    diagnostic = json.loads((observer.output / "stats-error.json").read_bytes())
                    self.assertEqual(diagnostic["bad_line_hex"], raw.hex())
                    self.assertEqual(diagnostic["exception_type"], "JSONDecodeError")
                    self.assertIsNotNone(observer.error)


class ShutdownProofTests(unittest.TestCase):
    def test_only_zero_or_sigterm_with_complete_matching_lifecycle_is_normal(self):
        for code in (0, 143):
            stopped = inspection(ROOT)
            stopped["State"].update(Running=False, ExitCode=code)
            self.assertTrue(
                runner.assess_shutdown(stopped, NORMAL_STOP_LOGS, server_pid=7)["normal_shutdown"]
            )
        variants = (
            (137, False, NORMAL_STOP_LOGS, 7),
            (143, True, NORMAL_STOP_LOGS, 7),
            (143, False, None, 7),
            (143, False, "Application shutdown complete.", 7),
            (143, False, NORMAL_STOP_LOGS + "timeout graceful shutdown exceeded", 7),
            (143, False, NORMAL_STOP_LOGS, 8),
        )
        for code, oom, logs, pid in variants:
            with self.subTest(code=code, oom=oom, logs=logs, pid=pid):
                stopped = inspection(ROOT)
                stopped["State"].update(Running=False, ExitCode=code, OOMKilled=oom)
                self.assertFalse(
                    runner.assess_shutdown(stopped, logs, server_pid=pid)["normal_shutdown"]
                )


if __name__ == "__main__":
    unittest.main()
