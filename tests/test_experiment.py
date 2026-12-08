"""Lifecycle doubles verify cleanup; they are never throughput evidence."""

import json
import os
import subprocess
import tempfile
import unittest
from concurrent.futures import Future
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psutil
from confluent_kafka import ConsumerGroupState, TopicPartition
from confluent_kafka.admin import OffsetSpec

import ctr_platform.experiment as experiment_module
from ctr_platform.artifacts import file_sha256
from ctr_platform.experiment import (
    _ResourceMonitor,
    _stop_children,
    _verified_worker,
    _wait_for_ready,
    run_experiment,
)
from ctr_platform.telemetry import PredictionTiming, WorkerDiagnostics


class Process:
    def __init__(self, pid, registry=None, parent_pid=None):
        self.pid = pid
        self.affinity = [0, 1, 2, 3]
        self.registry = registry
        self.parent_pid = parent_pid
        self.alive = True
        self.terminated = False

    def cpu_affinity(self, values=None):
        if values is not None:
            self.affinity = list(values)
        return list(self.affinity)

    def create_time(self):
        return float(self.pid)

    def parents(self):
        parents = []
        current = self
        while current.parent_pid is not None:
            current = self.registry[current.parent_pid]
            parents.append(current)
        return parents

    def is_running(self):
        return self.alive

    def children(self, recursive=False):
        return [
            process for process in (self.registry or {}).values() if process.parent_pid == self.pid
        ]

    def wait(self, timeout):
        if self.alive:
            raise subprocess.TimeoutExpired("fake actual worker", timeout)
        return 0

    def terminate(self):
        self.terminated = True
        self.alive = False

    def kill(self):
        self.terminate()

    def cpu_times(self):
        return SimpleNamespace(user=0.25, system=0.05)

    def memory_info(self):
        return SimpleNamespace(rss=128 * 1024 * 1024)

    def num_threads(self):
        return 3


class Child:
    def __init__(self, pid):
        self.pid = pid
        self.returncode = None
        self.waited = False
        self.terminated = False
        self.on_exit = None

    def poll(self):
        return self.returncode

    def wait(self, timeout):
        self.waited = True
        if self.returncode is None:
            self.returncode = 0
        if self.on_exit is not None:
            self.on_exit()
        return self.returncode

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.terminated = True


class ExperimentTests(unittest.TestCase):
    @staticmethod
    def write_diagnostics(path, pid, bundle_id):
        with WorkerDiagnostics(path, pid=pid, bundle_id=bundle_id) as writer:
            with writer.batch(1, 10, 20) as batch:
                batch.record_prediction(PredictionTiming(1, 20, 30, 30, 40, 50))
                batch.observe_delivery(None, observed_ns=60)
                batch.add_span("commit", 70, 80)
                batch.set_outcomes(
                    {"consumed": 1, "scored": 1, "expired": 0, "invalid": 0, "dead_lettered": 0}
                )
            for role in ("producer", "consumer"):
                writer.stats_callback(role)(
                    json.dumps(
                        {
                            "name": "same-native-client",
                            "type": role,
                            "ts": 1,
                            "brokers": {},
                            "topics": {},
                        }
                    )
                )

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "source.jsonl"
        self.data.write_text("unused lifecycle fixture\n")
        self.bundle = self.root / "bundle"
        self.bundle.mkdir()
        manifest = {"format_version": 1, "files": {}}
        (self.bundle / "manifest.json").write_text(json.dumps(manifest))
        self.bundle_id = sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.parent = Process(os.getpid())
        self.handles = {os.getpid(): self.parent}
        self.children = []
        self.commands = []
        self.redirect_workers = False
        self.ready_override = {}

        def spawn(command, **kwargs):
            child = Child(os.getpid() + 1000 + 10 * len(self.children))
            self.children.append(child)
            self.commands.append((command, kwargs))
            launcher = process(child.pid)
            actual_pid = child.pid + 1 if self.redirect_workers else child.pid
            actual = process(actual_pid)
            if actual_pid != child.pid:
                actual.parent_pid = child.pid
            child.actual_pid = actual_pid

            def exited():
                launcher.alive = False
                actual.alive = False

            child.on_exit = exited
            ready = Path(command[command.index("--ready-file") + 1])
            prefix = command[command.index("--topic-prefix") + 1]
            ready.write_text(
                json.dumps(
                    {
                        "pid": actual_pid,
                        "bundle_id": self.bundle_id,
                        "assignment": [[f"{prefix}.requests", 0]],
                        **self.ready_override,
                    }
                )
            )
            diagnostics = Path(command[command.index("--diagnostics-file") + 1])
            self.write_diagnostics(diagnostics, actual_pid, self.bundle_id)
            return child

        def process(pid=None):
            pid = os.getpid() if pid is None else pid
            if pid not in self.handles:
                self.handles[pid] = Process(pid, registry=self.handles)
            return self.handles[pid]

        self.spawn = self._patch("ctr_platform.experiment.subprocess.Popen", side_effect=spawn)
        # Lifecycle doubles must not intercept platform.py's cold Windows
        # subprocess probes and mistake them for owned inference workers.
        self._patch("ctr_platform.experiment._runtime", return_value={"scope": "lifecycle_double"})
        self.provision = self._patch("ctr_platform.experiment.create_topics")
        self.readiness = self._patch(
            "ctr_platform.experiment._wait_for_ready",
            return_value={"state": "STABLE", "members": 2},
        )
        self.benchmark = self._patch(
            "ctr_platform.experiment.run_benchmark",
            return_value={"claim_valid": True, "counts": {"completed": 10}},
        )
        self.process_factory = self._patch(
            "ctr_platform.experiment.psutil.Process", side_effect=process
        )
        self.monitor = self._patch("ctr_platform.experiment._ResourceMonitor")
        self.monitor.return_value.errors = []
        self.monitor.return_value.sample_count = 1
        self.monitor.return_value.complete_lag_samples = 1
        self._patch("ctr_platform.experiment._is_linux", return_value=False)
        self._patch(
            "ctr_platform.experiment._source_snapshot",
            return_value={"files": {}, "sha256": "test-code"},
        )

    def _patch(self, target, **kwargs):
        context = patch(target, **kwargs)
        result = context.start()
        self.addCleanup(context.stop)
        return result

    def experiment(self, **kwargs):
        return run_experiment(
            self.data,
            self.bundle,
            self.root / "experiment",
            warmup_seconds=0,
            measure_seconds=1,
            drain_seconds=1,
            **kwargs,
        )

    def test_invalid_cpu_masks_fail_before_topics_or_children(self):
        for mask in ([], [True], [1, 1], [-1], [99]):
            with self.subTest(mask=mask), self.assertRaises((ValueError, TypeError)):
                self.experiment(worker_cpu_ids=mask)
        self.provision.assert_not_called()
        self.spawn.assert_not_called()

    def native_environment(self):
        from tests.test_environment_ledger import ledger

        evidence = ledger()
        evidence["bootstrap_servers"] = "127.0.0.1:9092"
        runner = evidence["resources"]["runner"]
        runner["source_cpu_ids"], runner["worker_cpu_ids"] = [2, 3], [0, 1]
        runner["host"]["logical_cpus"] = 4
        runner["host"]["physical_cpus_reported"] = 2
        path = self.root / "native-environment.json"
        path.write_text(json.dumps(evidence), encoding="utf-8")
        return path, evidence

    def test_native_environment_binds_runtime_and_existing_verified_cpu_masks(self):
        path, evidence = self.native_environment()
        with patch(
            "ctr_platform.experiment._runtime", return_value=evidence["resources"]["runner"]["host"]
        ):
            report = self.experiment(
                broker_environment_path=path, source_cpu_ids=[2, 3], worker_cpu_ids=[0, 1]
            )
        self.assertEqual(evidence, report["experiment"]["broker_environment"])
        self.assertEqual(file_sha256(path), report["experiment"]["broker_environment_sha256"])
        self.assertTrue(report["experiment"]["broker_environment_unchanged"])

    def test_native_environment_host_mismatch_rejects_before_topics_and_workers(self):
        path, evidence = self.native_environment()
        actual = {**evidence["resources"]["runner"]["host"], "ram_bytes": 123}
        with patch("ctr_platform.experiment._runtime", return_value=actual):
            with self.assertRaisesRegex(ValueError, "host"):
                self.experiment(
                    broker_environment_path=path, source_cpu_ids=[2, 3], worker_cpu_ids=[0, 1]
                )
        self.provision.assert_not_called()
        self.spawn.assert_not_called()

    def test_native_environment_checks_the_process_observer_mask_before_publication(self):
        path, evidence = self.native_environment()
        with (
            patch(
                "ctr_platform.experiment._runtime",
                return_value=evidence["resources"]["runner"]["host"],
            ),
            patch("ctr_platform.experiment.ProcessResourceMonitor") as isolated,
        ):
            monitor = isolated.return_value
            monitor.errors = []
            monitor.sample_count = monitor.complete_lag_samples = 1
            monitor.metadata = {"pid": 9001, "affinity": [0, 1]}
            with self.assertRaisesRegex(ValueError, "observer"):
                self.experiment(
                    broker_environment_path=path,
                    source_cpu_ids=[2, 3],
                    worker_cpu_ids=[0, 1],
                    resource_monitor_mode="process",
                )
        self.benchmark.assert_not_called()
        self.assertTrue(all(child.waited for child in self.children))

    def test_linux_reference_launch_is_pinned_before_import_and_threads_are_verified(self):
        self.parent.affinity = [2, 3]
        with (
            patch("ctr_platform.experiment._is_linux", return_value=True),
            patch.dict(os.environ, {"CTR_REFERENCE_CPU_IDS": "0,1,2,3"}),
            patch("ctr_platform.experiment._effective_cpuset", return_value="0-3"),
            patch("ctr_platform.experiment.shutil.which", return_value="/usr/bin/taskset"),
            patch(
                "ctr_platform.experiment._verify_thread_affinity",
                side_effect=lambda process, mask: {
                    "pid": process.pid,
                    "expected_mask": mask,
                    "tids": {str(process.pid): mask},
                },
            ) as verify,
        ):
            result = self.experiment(worker_cpu_ids=[0, 1], source_cpu_ids=[2, 3])
        command, kwargs = self.commands[0]
        self.assertEqual(["/usr/bin/taskset", "--cpu-list", "0,1"], command[:3])
        self.assertEqual(2, verify.call_count)
        self.assertEqual([2, 3], self.parent.affinity)
        self.assertEqual("1", kwargs["env"]["OMP_NUM_THREADS"])
        self.assertEqual([0, 1, 2, 3], result["experiment"]["cpu_budget"]["declared_ids"])
        self.assertIn("thread_affinity", result["experiment"]["workers"][0])

    def test_thread_affinity_mismatch_stops_before_the_source_runs(self):
        with (
            patch("ctr_platform.experiment._is_linux", return_value=True),
            patch("ctr_platform.experiment.shutil.which", return_value="/usr/bin/taskset"),
            patch(
                "ctr_platform.experiment._verify_thread_affinity",
                side_effect=RuntimeError("TID mask mismatch"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "TID mask"):
                self.experiment(worker_cpu_ids=[0, 1], source_cpu_ids=[2, 3])
        self.benchmark.assert_not_called()
        self.assertTrue(all(child.waited for child in self.children))
        self.assertEqual([0, 1, 2, 3], self.parent.affinity)

    def test_changed_broker_evidence_invalidates_run_without_replacing_captured_bytes(self):
        evidence = {
            "format_version": 1,
            "bootstrap_servers": "127.0.0.1:9092",
            "image_digest": "sha256:" + "a" * 64,
            "compose_configuration": {"services": {"kafka": {}}},
            "resources": {
                role: {"cpuset_cpus": "0-3", "cpu_max": "200000 100000", "memory_max": "2147483648"}
                for role in ("broker", "runner")
            },
        }
        path = self.root / "broker.json"
        path.write_text(json.dumps(evidence))
        original_hash = file_sha256(path)

        def source(*_args, **_kwargs):
            path.write_text(json.dumps({**evidence, "changed": True}))
            return {"claim_valid": True, "counts": {"completed": 10}}

        self.benchmark.side_effect = source
        report = self.experiment(broker_environment_path=path)
        self.assertFalse(report["claim_valid"])
        self.assertFalse(report["experiment"]["broker_environment_unchanged"])
        self.assertEqual(original_hash, report["experiment"]["broker_environment_sha256"])
        self.assertEqual(evidence, report["experiment"]["broker_environment"])

    def test_shared_worker_mask_and_source_affinity_are_recorded_and_restored(self):
        result = self.experiment(
            workers=2,
            worker_cpu_ids=[0, 1],
            source_cpu_ids=[2, 3],
            audit_writer_mode="split",
            audit_buffer_bytes=1048576,
            source_encoding_mode="prepared",
            source_poll_tail_ns=500000,
        )
        self.assertEqual(self.benchmark.call_args.kwargs["audit_writer_mode"], "split")
        self.assertEqual(self.benchmark.call_args.kwargs["audit_buffer_bytes"], 1048576)
        self.assertEqual(self.benchmark.call_args.kwargs["source_encoding_mode"], "prepared")
        self.assertEqual(self.benchmark.call_args.kwargs["source_poll_tail_ns"], 500000)
        self.assertEqual(result["experiment"]["requested"]["source_poll_tail_ns"], 500000)
        self.assertEqual(result["experiment"]["requested"]["source_encoding_mode"], "prepared")
        self.assertEqual(result["experiment"]["requested"]["audit_writer_mode"], "split")
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])
        self.assertEqual(
            [self.handles[child.pid].affinity for child in self.children], [[0, 1], [0, 1]]
        )
        self.assertTrue(all(child.waited for child in self.children))
        self.assertFalse(any(child.terminated for child in self.children))
        self.assertTrue(result["claim_valid"])
        for command, kwargs in self.commands:
            self.assertIn("--stop-file", command)
            self.assertIn("--diagnostics-file", command)
            self.assertEqual(kwargs["env"]["OMP_NUM_THREADS"], "1")
            self.assertEqual(kwargs["env"]["OPENBLAS_NUM_THREADS"], "1")
            self.assertFalse(kwargs.get("shell", False))
        self.assertTrue((self.root / "experiment" / "stop").exists())

    def test_explicit_verified_startup_masks_are_passed_to_thread_monitor(self):
        def reordered_affinity(process, values=None):
            if values is not None:
                process.affinity = list(values)
            return list(reversed(process.affinity))

        with patch.object(Process, "cpu_affinity", reordered_affinity):
            self.experiment(workers=2, source_cpu_ids=[2, 3], worker_cpu_ids=[0, 1])
        # Preserve verified startup observations, not a new sample or requested list.
        self.assertEqual(self.monitor.call_args.kwargs["expected_source_mask"], [3, 2])
        self.assertEqual(self.monitor.call_args.kwargs["expected_worker_masks"], [[1, 0], [1, 0]])

    def test_unrequested_source_and_worker_masks_do_not_become_monitor_expectations(self):
        self.experiment()
        self.assertIsNone(self.monitor.call_args.kwargs.get("expected_source_mask"))
        self.assertIsNone(self.monitor.call_args.kwargs.get("expected_worker_masks"))

    def test_source_expectation_does_not_invent_a_worker_expectation(self):
        self.experiment(source_cpu_ids=[2, 3])
        self.assertEqual([2, 3], self.monitor.call_args.kwargs["expected_source_mask"])
        self.assertIsNone(self.monitor.call_args.kwargs["expected_worker_masks"])

    def test_worker_expectation_does_not_invent_a_source_expectation(self):
        self.experiment(worker_cpu_ids=[0, 1])
        self.assertEqual([[0, 1]], self.monitor.call_args.kwargs["expected_worker_masks"])
        self.assertIsNone(self.monitor.call_args.kwargs["expected_source_mask"])

    def test_explicit_verified_startup_masks_are_passed_to_process_monitor(self):
        with patch("ctr_platform.experiment.ProcessResourceMonitor") as isolated:
            monitor = isolated.return_value
            monitor.errors = []
            monitor.sample_count = monitor.complete_lag_samples = 1
            monitor.metadata = {"pid": 9001, "affinity": [2, 3]}
            self.experiment(
                workers=2,
                source_cpu_ids=[2, 3],
                worker_cpu_ids=[0, 1],
                resource_monitor_mode="process",
            )
        self.assertEqual([2, 3], isolated.call_args.kwargs["expected_source_mask"])
        self.assertEqual([[0, 1], [0, 1]], isolated.call_args.kwargs["expected_worker_masks"])

    def test_sampled_runtime_drift_invalidates_claim_after_normal_cleanup(self):
        samplers = []

        def make_monitor(*args, **kwargs):
            sampler = _ResourceMonitor(*args, **kwargs)
            # Run the real sampler deterministically inside the fake source,
            # after actual startup mask verification, with no Kafka/native work.
            sampler.start = sampler.finish = Mock()
            samplers.append(sampler)
            return sampler

        def source(*_args, **_kwargs):
            self.parent.affinity = [0, 1]
            samplers[0]._run()
            return {"claim_valid": True}

        def lag(*_args):
            samplers[0]._stop.set()
            return {"lag_sample_complete": True}

        self.monitor.side_effect = make_monitor
        self.benchmark.side_effect = source
        with (
            patch("ctr_platform.experiment.Consumer"),
            patch("ctr_platform.experiment.AdminClient"),
            patch("ctr_platform.experiment._fresh_lag_snapshot", side_effect=lag),
        ):
            result = self.experiment(source_cpu_ids=[2, 3], worker_cpu_ids=[0, 1])
        self.assertFalse(result["claim_valid"])
        self.assertIn("CPU affinity mismatch", result["experiment"]["monitor_errors"][0])
        self.assertEqual(1, result["experiment"]["complete_lag_samples"])
        self.assertEqual([0, 1, 2, 3], self.parent.affinity)
        self.assertTrue(all(child.waited for child in self.children))

    def test_invalid_writer_mode_refuses_topic_creation_or_process_launch(self):
        with self.assertRaisesRegex(ValueError, "audit_writer_mode"):
            self.experiment(audit_writer_mode="untracked")
        self.provision.assert_not_called()
        self.spawn.assert_not_called()

    def test_invalid_buffer_size_refuses_topic_creation_or_process_launch(self):
        for size in (True, 4095, 1048577):
            with self.subTest(size=size), self.assertRaises(ValueError):
                self.experiment(audit_buffer_bytes=size)
        self.provision.assert_not_called()
        self.spawn.assert_not_called()

    def test_fatal_audit_cleanup_still_reaps_owned_workers_and_restores_affinity(self):
        from ctr_platform.trace_io import FatalAuditCleanupError

        self.benchmark.side_effect = FatalAuditCleanupError("writer still alive")
        with self.assertRaises(FatalAuditCleanupError):
            self.experiment(source_cpu_ids=[2])
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])
        self.assertTrue(all(child.waited for child in self.children), repr(self.commands))
        failure = json.loads((self.root / "experiment/failure.json").read_text())
        self.assertIn("FatalAuditCleanupError", failure["error"])

    def test_fatal_cleanup_cannot_be_downgraded_by_failure_reporting(self):
        from ctr_platform.artifacts import write_json
        from ctr_platform.trace_io import FatalAuditCleanupError

        fatal = FatalAuditCleanupError("writer still alive")
        self.benchmark.side_effect = fatal

        def report(path, data):
            if path.name == "failure.json":
                raise OSError("failure volume unavailable")
            return write_json(path, data)

        with patch("ctr_platform.experiment.write_json", side_effect=report):
            with self.assertRaises(FatalAuditCleanupError) as raised:
                self.experiment(source_cpu_ids=[2])
        self.assertIs(raised.exception, fatal)
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])
        self.assertTrue(all(child.waited for child in self.children))

    def test_fatal_cleanup_does_not_depend_on_post_cleanup_source_inspection(self):
        from ctr_platform.trace_io import FatalAuditCleanupError

        fatal = FatalAuditCleanupError("writer still alive")
        self.benchmark.side_effect = fatal
        with patch(
            "ctr_platform.experiment._source_snapshot",
            side_effect=[{"files": {}, "sha256": "test-code"}, OSError("inspection unavailable")],
        ) as inspect:
            with self.assertRaises(FatalAuditCleanupError) as raised:
                self.experiment()
        self.assertIs(raised.exception, fatal)
        self.assertEqual(inspect.call_count, 1)

    def test_source_failure_stops_workers_and_restores_parent(self):
        self.benchmark.side_effect = RuntimeError("source failed")
        with self.assertRaisesRegex(RuntimeError, "source failed"):
            self.experiment(source_cpu_ids=[2])
        self.assertTrue(self.children[0].waited)
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])
        self.assertTrue((self.root / "experiment" / "failure.json").exists())

    def test_partial_launch_failure_still_stops_first_worker(self):
        original = self.spawn.side_effect
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("second launch failed")
            return original(*args, **kwargs)

        self.spawn.side_effect = fail_second
        with self.assertRaisesRegex(OSError, "second launch"):
            self.experiment(workers=2, source_cpu_ids=[2])
        self.assertEqual(len(self.children), 1)
        self.assertTrue(self.children[0].waited)
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_readiness_failure_never_starts_source(self):
        self.readiness.side_effect = TimeoutError("group unstable")
        with self.assertRaisesRegex(TimeoutError, "unstable"):
            self.experiment()
        self.benchmark.assert_not_called()
        self.assertTrue(self.children[0].waited)

    def test_partial_lag_samples_do_not_establish_complete_resource_evidence(self):
        self.monitor.return_value.complete_lag_samples = 0
        result = self.experiment()
        self.assertFalse(result["claim_valid"])
        self.assertEqual(result["experiment"]["resource_samples"], 1)
        self.assertEqual(result["experiment"]["complete_lag_samples"], 0)

    def test_redirector_actual_worker_is_pinned_monitored_and_recorded(self):
        self.redirect_workers = True
        result = self.experiment(worker_cpu_ids=[0, 1], source_cpu_ids=[2, 3])
        launcher = self.children[0]
        actual = self.handles[launcher.actual_pid]
        monitored = self.monitor.call_args.args[4]
        self.assertEqual([handle.pid for handle in monitored], [actual.pid])
        self.assertEqual(actual.affinity, [0, 1])
        worker = result["experiment"]["workers"][0]
        self.assertEqual(worker["launcher_pid"], launcher.pid)
        self.assertEqual(worker["pid"], actual.pid)
        self.assertNotEqual(worker["pid"], worker["launcher_pid"])
        self.assertTrue(result["experiment"]["worker_exits"][0]["actual_exited"])

    def test_unowned_readiness_pid_is_never_pinned_or_monitored(self):
        self.ready_override = {"pid": os.getpid() + 999_999}
        with self.assertRaisesRegex(ValueError, "owned|descendant"):
            self.experiment(worker_cpu_ids=[0, 1])
        unrelated = self.handles[self.ready_override["pid"]]
        self.assertEqual(unrelated.affinity, [0, 1, 2, 3])
        self.assertFalse(unrelated.terminated)
        self.monitor.assert_not_called()
        self.benchmark.assert_not_called()

    def test_readiness_bundle_mismatch_refuses_publication(self):
        self.ready_override = {"bundle_id": "wrong-bundle"}
        with self.assertRaisesRegex(ValueError, "bundle"):
            self.experiment()
        self.benchmark.assert_not_called()

    def test_log_close_failure_still_reaps_workers_and_restores_affinity(self):
        original_open = Path.open

        class FailingLog:
            def __init__(self, stream):
                self.stream = stream

            def close(self):
                self.stream.close()
                raise OSError("injected log close failure")

        def open_with_fault(path, *args, **kwargs):
            stream = original_open(path, *args, **kwargs)
            return FailingLog(stream) if path.name.endswith(".log") else stream

        with patch("ctr_platform.experiment.Path.open", autospec=True, side_effect=open_with_fault):
            with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
                self.experiment(source_cpu_ids=[2])
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])
        failure = json.loads((self.root / "experiment" / "failure.json").read_text())
        self.assertTrue(
            all(child.waited for child in self.children),
            msg={
                "children": [(child.pid, child.waited) for child in self.children],
                "commands": [command for command, _kwargs in self.commands],
                "failure": failure,
            },
        )
        self.assertTrue(
            any("log close" in error for error in failure["experiment"]["cleanup_errors"])
        )

    def test_shutdown_escalates_only_after_grace_and_reaps_every_child(self):
        events = []

        class StubbornChild(Child):
            def wait(self, timeout):
                events.append(("wait", self.pid))
                if not self.terminated:
                    raise subprocess.TimeoutExpired("test-child", timeout)
                self.returncode = -1
                return -1

            def terminate(self):
                events.append(("terminate", self.pid))
                self.terminated = True

        children = [StubbornChild(1), StubbornChild(2)]
        errors = _stop_children(children, self.root / "stop")
        self.assertEqual(events[:2], [("wait", 1), ("wait", 2)])
        self.assertTrue(all(child.terminated for child in children))
        self.assertTrue(all(child.returncode == -1 for child in children))
        self.assertEqual(len(errors), 2)

    def test_actual_descendant_is_reaped_even_if_launcher_exited(self):
        launcher = Child(100)
        launcher.returncode = 0
        actual = Process(101)
        errors = _stop_children([launcher], self.root / "stop", worker_processes=[actual])
        self.assertTrue(actual.terminated)
        self.assertFalse(actual.alive)
        self.assertTrue(any("101" in error for error in errors))

    def test_stubborn_actual_descendant_is_killed_after_termination_and_all_launchers_wait(self):
        events = []

        class StubbornActual(Process):
            def wait(self, timeout):
                events.append("actual-wait")
                if self.alive:
                    raise psutil.TimeoutExpired(timeout, pid=self.pid)
                return -9

            def terminate(self):
                events.append("actual-terminate")
                raise OSError("injected terminate refusal")

            def kill(self):
                events.append("actual-kill")
                self.alive = False

        launchers = [Child(101), Child(201)]
        actual = StubbornActual(102)
        errors = _stop_children(launchers, self.root / "stop", worker_processes=[actual])
        self.assertTrue(all(launcher.waited for launcher in launchers))
        self.assertFalse(actual.alive)
        self.assertLess(events.index("actual-terminate"), events.index("actual-kill"))
        self.assertEqual(events.count("actual-wait"), 3)
        self.assertTrue(any("terminate failed" in error for error in errors))

    def test_unexpected_worker_exit_invalidates_run_even_when_benchmark_returned(self):
        def failed_worker(*_args, **_kwargs):
            self.children[0].returncode = 7
            return {"claim_valid": True}

        self.benchmark.side_effect = failed_worker
        with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
            self.experiment(source_cpu_ids=[2])
        self.assertTrue(self.children[0].waited)
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])
        failure = json.loads((self.root / "experiment" / "failure.json").read_text())
        self.assertEqual(failure["experiment"]["worker_exits"][0]["returncode"], 7)
        self.assertFalse((self.root / "experiment" / "experiment.json").exists())

    def test_reused_launcher_pid_cannot_authorize_foreign_process(self):
        launcher = Child(101)
        original = Process(101)
        reused = Process(101)
        reused.create_time = Mock(return_value=999.0)
        actual = Process(102)
        actual.parents = Mock(return_value=[reused])
        self.handles[102] = actual
        ready = self.root / "pid-reuse.ready.json"
        ready.write_text(
            json.dumps({"pid": 102, "bundle_id": self.bundle_id, "assignment": [["requests", 0]]})
        )
        with self.assertRaisesRegex(ValueError, "owned launcher descendant"):
            _verified_worker(launcher, original, ready, self.bundle_id, "requests")
        self.assertEqual(actual.affinity, [0, 1, 2, 3])
        self.assertFalse(actual.terminated)

    def test_invalid_readiness_is_rejected_before_any_pid_lookup_or_control(self):
        launcher, handle = Child(101), Process(101)
        base = {"pid": 102, "bundle_id": self.bundle_id, "assignment": [["requests", 0]]}
        invalid_records = [
            [],
            {**base, "unexpected": True},
            {**base, "pid": True},
            {**base, "pid": 0},
            {**base, "assignment": "requests"},
            {**base, "assignment": [["requests", 0]] * 13},
            {**base, "assignment": [["foreign-production", 0]]},
            {**base, "assignment": [["requests", True]]},
            {**base, "assignment": [["requests", 12]]},
            {**base, "assignment": [["requests", 0], ["requests", 0]]},
        ]
        ready = self.root / "invalid.ready.json"
        for raw in invalid_records:
            with self.subTest(raw=raw):
                ready.write_text(json.dumps(raw))
                self.process_factory.reset_mock()
                with self.assertRaises(ValueError):
                    _verified_worker(launcher, handle, ready, self.bundle_id, "requests")
                self.process_factory.assert_not_called()

    def test_dead_actual_worker_is_refused_before_cpu_control(self):
        launcher, handle = Child(101), Process(101)
        handle.alive = False
        ready = self.root / "dead.ready.json"
        ready.write_text(
            json.dumps({"pid": 101, "bundle_id": self.bundle_id, "assignment": [["requests", 0]]})
        )
        with self.assertRaisesRegex(ValueError, "no longer running"):
            _verified_worker(launcher, handle, ready, self.bundle_id, "requests")
        self.assertEqual(handle.affinity, [0, 1, 2, 3])

    def test_broker_readiness_requires_stable_complete_group_after_transient_error(self):
        child = Child(101)
        ready = self.root / "group.ready.json"
        ready.write_text("{}")
        member = SimpleNamespace(
            member_id="member-1",
            client_id="worker-1",
            assignment=SimpleNamespace(topic_partitions=[TopicPartition("requests", 0)]),
        )
        failed, incomplete, complete = Future(), Future(), Future()
        failed.set_exception(RuntimeError("coordinator temporarily unavailable"))
        incomplete.set_result(SimpleNamespace(state=ConsumerGroupState.STABLE, members=[]))
        complete.set_result(SimpleNamespace(state=ConsumerGroupState.STABLE, members=[member]))
        with (
            patch("ctr_platform.experiment.AdminClient") as admin,
            patch("ctr_platform.experiment.time.sleep"),
        ):
            admin.return_value.describe_consumer_groups.side_effect = [
                {"group": future} for future in (failed, incomplete, complete)
            ]
            result = _wait_for_ready("127.0.0.1:9092", "group", [child], [ready])
        self.assertEqual(result["state"], "STABLE")
        self.assertEqual(result["members"], 1)
        self.assertEqual(result["assignments"][0]["partitions"], [["requests", 0]])
        self.assertEqual(admin.return_value.describe_consumer_groups.call_count, 3)

    def test_broker_readiness_refuses_exited_worker_without_querying_group(self):
        child = Child(101)
        child.returncode = 7
        with patch("ctr_platform.experiment.AdminClient") as admin:
            with self.assertRaisesRegex(RuntimeError, "exited before readiness: 7"):
                _wait_for_ready("127.0.0.1:9092", "group", [child], [self.root / "absent.ready"])
        admin.return_value.describe_consumer_groups.assert_not_called()

    def test_missing_readiness_marker_times_out_without_publishing_or_group_query(self):
        with (
            patch("ctr_platform.experiment.AdminClient") as admin,
            patch("ctr_platform.experiment.READINESS_TIMEOUT_S", 0),
        ):
            with self.assertRaisesRegex(TimeoutError, "did not stabilize"):
                _wait_for_ready(
                    "127.0.0.1:9092", "group", [Child(101)], [self.root / "absent.ready"]
                )
        admin.return_value.describe_consumer_groups.assert_not_called()

    def test_monitor_error_invalidates_evidence_but_preserves_cleanup(self):
        self.monitor.return_value.errors = ["coordinator failed during lag sample"]
        result = self.experiment(source_cpu_ids=[2])
        self.assertFalse(result["claim_valid"])
        self.assertTrue(self.children[0].waited)
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_capture_closure_reaps_runtime_before_benchmark_postprocessing(self):
        def benchmark(*args, **kwargs):
            self.assertIn("on_capture_closed", kwargs)
            kwargs["on_capture_closed"]()
            self.monitor.return_value.finish.assert_called_once_with()
            self.assertTrue(all(child.waited for child in self.children))
            kwargs["on_capture_closed"]()  # Outer finally must also be idempotent.
            return {"claim_valid": True, "counts": {"completed": 10}}

        self.benchmark.side_effect = benchmark
        self.experiment()
        self.monitor.return_value.finish.assert_called_once_with()

    def test_ordinary_observer_closure_failure_preserves_postprocessing_then_fails(self):
        postprocessed = []
        self.monitor.return_value.finish.side_effect = RuntimeError("controlled terminal failure")

        def benchmark(*args, **kwargs):
            self.assertIn("on_capture_closed", kwargs)
            kwargs["on_capture_closed"]()
            self.assertTrue(all(child.waited for child in self.children))
            postprocessed.append(True)
            return {"claim_valid": True, "counts": {"completed": 10}}

        self.benchmark.side_effect = benchmark
        with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
            self.experiment()
        self.assertEqual(postprocessed, [True])
        self.assertFalse((self.root / "experiment" / "experiment.json").exists())

    def test_fatal_observer_at_closure_reaps_workers_before_aborting_postprocessing(self):
        from ctr_platform.resource_observer import FatalResourceObserverCleanupError

        fatal = FatalResourceObserverCleanupError("controlled unreaped observer")
        self.monitor.return_value.finish.side_effect = fatal
        postprocessed = []

        def benchmark(*args, **kwargs):
            kwargs["on_capture_closed"]()
            postprocessed.append(True)

        self.benchmark.side_effect = benchmark
        with self.assertRaises(FatalResourceObserverCleanupError) as raised:
            self.experiment(source_cpu_ids=[2])
        self.assertIs(raised.exception, fatal)
        self.assertTrue(all(child.waited for child in self.children))
        self.assertEqual(postprocessed, [])
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_process_monitor_uses_verified_worker_identities_and_existing_source_mask(self):
        with patch("ctr_platform.experiment.ProcessResourceMonitor", create=True) as isolated:
            monitor = isolated.return_value
            monitor.errors = []
            monitor.sample_count = monitor.complete_lag_samples = 3
            monitor.metadata = {"pid": 9001, "scope": "lifecycle_double"}
            result = self.experiment(
                resource_monitor_mode="process",
                source_cpu_ids=[2, 3],
                worker_cpu_ids=[0, 1],
            )
            self.monitor.assert_not_called()
            monitor.start.assert_called_once_with()
            monitor.finish.assert_called_once_with()
            self.assertEqual([2, 3], isolated.call_args.kwargs["source_mask"])
            identities = isolated.call_args.args[4]
            self.assertEqual(
                [row["pid"] for row in result["experiment"]["workers"]],
                [row.pid for row in identities],
            )
            self.assertEqual(self.parent.pid, isolated.call_args.args[5].pid)
            self.assertEqual("process", result["experiment"]["requested"]["resource_monitor_mode"])
            self.assertEqual(9001, result["experiment"]["resource_monitor"]["pid"])
            self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_observer_startup_failure_cannot_publish_or_skip_worker_cleanup(self):
        with patch("ctr_platform.experiment.ProcessResourceMonitor", create=True) as isolated:
            monitor = isolated.return_value
            monitor.start.side_effect = RuntimeError("child rejected PID identity")
            monitor.errors = ["ready failed"]
            monitor.sample_count = monitor.complete_lag_samples = 0
            monitor.metadata = {"scope": "failed lifecycle_double"}
            with self.assertRaisesRegex(RuntimeError, "child rejected PID identity"):
                self.experiment(resource_monitor_mode="process", source_cpu_ids=[2, 3])
        self.benchmark.assert_not_called()
        self.assertTrue(all(child.waited for child in self.children))
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_hung_monitor_shutdown_cannot_skip_workers_or_affinity_restore(self):
        self.monitor.return_value.finish.side_effect = RuntimeError(
            "resource monitor did not stop within its bound"
        )
        with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
            self.experiment(source_cpu_ids=[2])
        self.assertTrue(self.children[0].waited)
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])
        failure = json.loads((self.root / "experiment" / "failure.json").read_text())
        self.assertTrue(
            any("monitor shutdown" in error for error in failure["experiment"]["cleanup_errors"])
        )

    def test_fatal_monitor_cleanup_is_deferred_until_owned_workers_are_reaped(self):
        class ObserverFatal(BaseException):
            pass

        fatal = ObserverFatal("observer could not be reaped")
        self.monitor.return_value.finish.side_effect = fatal
        with self.assertRaises(ObserverFatal) as raised:
            self.experiment(source_cpu_ids=[2])
        self.assertIs(fatal, raised.exception)
        self.assertTrue(all(child.waited for child in self.children))
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_observer_fatal_escalates_ordinary_failure_without_losing_its_cause(self):
        class ObserverFatal(BaseException):
            pass

        original = ValueError("source operation failed")
        fatal = ObserverFatal("observer could not be reaped")
        self.benchmark.side_effect = original
        self.monitor.return_value.finish.side_effect = fatal
        with self.assertRaises(ObserverFatal) as raised:
            self.experiment(source_cpu_ids=[2])
        self.assertIs(fatal, raised.exception)
        self.assertIs(original, fatal.__cause__)
        self.assertTrue(all(child.waited for child in self.children))
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_original_fatal_remains_authoritative_when_monitor_cleanup_also_fails(self):
        from ctr_platform.trace_io import FatalAuditCleanupError

        fatal = FatalAuditCleanupError("source writer still active")
        self.benchmark.side_effect = fatal
        self.monitor.return_value.finish.side_effect = KeyboardInterrupt()
        with self.assertRaises(FatalAuditCleanupError) as raised:
            self.experiment(source_cpu_ids=[2])
        self.assertIs(fatal, raised.exception)
        self.assertTrue(all(child.waited for child in self.children))
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_resource_monitor_watchdog_reports_thread_that_did_not_stop(self):
        from ctr_platform.resource_observer import FatalResourceObserverCleanupError

        monitor = _ResourceMonitor(
            self.root / "resources.jsonl", "127.0.0.1:9092", "group", "requests", [], self.parent
        )
        monitor._thread = Mock()
        monitor._thread.is_alive.return_value = True
        with self.assertRaisesRegex(FatalResourceObserverCleanupError, "did not stop"):
            monitor.finish()
        self.assertTrue(monitor._stop.is_set())
        monitor._thread.join.assert_called_once_with(timeout=6)

    def test_default_thread_unreaped_monitor_promotes_ordinary_failure_with_original_cause(self):
        from ctr_platform.resource_observer import FatalResourceObserverCleanupError

        monitor = _ResourceMonitor(
            self.root / "resources.jsonl", "fake:9092", "group", "requests", [], self.parent
        )
        monitor._thread = Mock()
        monitor._thread.is_alive.return_value = True
        self.monitor.return_value.finish.side_effect = monitor.finish
        original = ValueError("source failed before observer cleanup")
        self.benchmark.side_effect = original
        with self.assertRaises(FatalResourceObserverCleanupError) as raised:
            self.experiment(source_cpu_ids=[2])
        self.assertIs(raised.exception.__cause__, original)
        self.assertTrue(all(child.waited for child in self.children))
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])

    def test_partial_lag_monitor_sample_is_retained_without_joining_worker_group(self):
        monitor = _ResourceMonitor(
            self.root / "partial-resources.jsonl",
            "127.0.0.1:9092",
            "group",
            "requests",
            [Process(102)],
            self.parent,
            observer_process=Process(333),
        )
        observer = Mock()
        observer.committed.return_value = [
            SimpleNamespace(topic="requests", partition=part, offset=4, error=None)
            for part in range(12)
        ]

        def offsets(request, **_kwargs):
            high = next(iter(request.values())) is OffsetSpec.latest()
            result = {}
            for position in request:
                if high and position.partition == 11:
                    continue
                future = Future()
                future.set_result(SimpleNamespace(offset=10 if high else 0))
                result[position] = future
            if high:
                monitor._stop.set()
            return result

        with (
            patch("ctr_platform.experiment.Consumer", return_value=observer),
            patch("ctr_platform.experiment.AdminClient") as admin,
        ):
            admin.return_value.list_offsets.side_effect = offsets
            monitor._run()
        self.assertEqual(monitor.sample_count, 1)
        self.assertEqual(monitor.complete_lag_samples, 0)
        sample = json.loads(monitor.path.read_text())
        self.assertFalse(sample["lag_sample_complete"])
        self.assertIn("partition coordinates", sample["error"])
        self.assertEqual(sample["workers"][0]["pid"], 102)
        self.assertEqual(sample["observer"]["pid"], 333)
        self.assertAlmostEqual(sample["observer"]["cpu_seconds"], 0.3)
        for method in (observer.subscribe, observer.assign, observer.poll):
            method.assert_not_called()
        observer.close.assert_called_once()

    def test_runtime_affinity_drift_is_sticky_and_sampling_continues_without_repins(self):
        source, worker, own = self.parent, Process(102), Process(333)
        monitor = _ResourceMonitor(
            self.root / "placement-resources.jsonl",
            "unused",
            "group",
            "requests",
            [worker],
            source,
            observer_process=own,
            expected_source_mask=[2, 3],
            expected_worker_masks=[[0, 1]],
            expected_observer_mask=[2, 3],
        )
        masks = {
            source.pid: [[3, 2], [0, 1], [2, 3]],
            worker.pid: [[1, 0], [2, 3], [0, 1]],
            own.pid: [[2, 3], [0, 1], [3, 2]],
        }
        for process in (source, worker, own):
            process.cpu_affinity = Mock(side_effect=masks[process.pid])
        calls = []

        def lag(*_args):
            calls.append(True)
            if len(calls) == 3:
                monitor._stop.set()
            return {"lag_sample_complete": True}

        with (
            patch("ctr_platform.experiment.Consumer"),
            patch("ctr_platform.experiment.AdminClient"),
            patch("ctr_platform.experiment._fresh_lag_snapshot", side_effect=lag),
            patch.object(monitor._stop, "wait"),
        ):
            monitor._run()
        rows = [json.loads(line) for line in monitor.path.read_bytes().splitlines()]
        self.assertEqual(3, monitor.sample_count)
        self.assertEqual(3, monitor.complete_lag_samples)
        self.assertNotIn("placement_mismatches", rows[0])
        self.assertNotIn("placement_mismatches", rows[2])
        self.assertEqual(3, len(rows[1]["placement_mismatches"]))
        self.assertEqual(3, len(monitor.errors))
        for name, process, expected in (
            ("source", source, [2, 3]),
            ("workers", worker, [0, 1]),
            ("observer", own, [2, 3]),
        ):
            row = rows[1][name][0] if name == "workers" else rows[1][name]
            self.assertEqual(expected, row["expected_cpu_affinity"])
            self.assertFalse(row["affinity_matches_expected"])
            self.assertEqual(masks[process.pid][1], row["cpu_affinity"])
            self.assertEqual([unittest.mock.call()] * 3, process.cpu_affinity.call_args_list)
        self.assertTrue(rows[2]["source"]["affinity_matches_expected"])

    def test_unreadable_runtime_affinity_preserves_other_resources_and_lag(self):
        worker = Process(102)
        worker.cpu_affinity = Mock(side_effect=psutil.AccessDenied(worker.pid))
        monitor = _ResourceMonitor(
            self.root / "unreadable-placement.jsonl",
            "unused",
            "group",
            "requests",
            [worker],
            self.parent,
            expected_worker_masks=[[0, 1]],
        )

        def lag(*_args):
            monitor._stop.set()
            return {"lag_sample_complete": True}

        with (
            patch("ctr_platform.experiment.Consumer"),
            patch("ctr_platform.experiment.AdminClient"),
            patch("ctr_platform.experiment._fresh_lag_snapshot", side_effect=lag),
        ):
            monitor._run()
        row = json.loads(monitor.path.read_bytes())
        self.assertEqual(worker.pid, row["workers"][0]["pid"])
        self.assertEqual(3, row["workers"][0]["threads"])
        self.assertIsNone(row["workers"][0]["cpu_affinity"])
        self.assertFalse(row["workers"][0]["affinity_matches_expected"])
        self.assertNotIn("cpu_affinity", row["source"])
        self.assertTrue(row["lag_sample_complete"])
        self.assertIn("AccessDenied", row["placement_mismatches"][0])
        self.assertEqual(1, len(monitor.errors))

    def test_unrequested_runtime_masks_do_not_add_affinity_queries(self):
        self.parent.cpu_affinity = Mock(side_effect=AssertionError("unexpected affinity query"))
        monitor = _ResourceMonitor(
            self.root / "unrequested-placement.jsonl",
            "unused",
            "group",
            "requests",
            [],
            self.parent,
        )

        def lag(*_args):
            monitor._stop.set()
            return {"lag_sample_complete": True}

        with (
            patch("ctr_platform.experiment.Consumer"),
            patch("ctr_platform.experiment.AdminClient"),
            patch("ctr_platform.experiment._fresh_lag_snapshot", side_effect=lag),
        ):
            monitor._run()
        row = json.loads(monitor.path.read_bytes())
        self.parent.cpu_affinity.assert_not_called()
        self.assertNotIn("cpu_affinity", row["source"])
        self.assertFalse(monitor.errors)

    def test_lag_rpc_failure_is_audited_and_observer_is_closed(self):
        monitor = _ResourceMonitor(
            self.root / "failed-resources.jsonl",
            "127.0.0.1:9092",
            "group",
            "requests",
            [],
            self.parent,
        )
        observer = Mock()

        def failed(*_args, **_kwargs):
            monitor._stop.set()
            raise RuntimeError("offset RPC failed")

        observer.committed.side_effect = failed
        with (
            patch("ctr_platform.experiment.Consumer", return_value=observer),
            patch("ctr_platform.experiment.AdminClient"),
        ):
            monitor._run()
        self.assertEqual(monitor.sample_count, 1)
        self.assertEqual(monitor.complete_lag_samples, 0)
        self.assertIn("offset RPC failed", monitor.errors[0])
        self.assertIn("offset RPC failed", json.loads(monitor.path.read_text())["error"])
        observer.close.assert_called_once()

    def test_monitor_construction_failure_is_reported_without_false_samples(self):
        monitor = _ResourceMonitor(
            self.root / "absent-resources.jsonl",
            "127.0.0.1:9092",
            "group",
            "requests",
            [],
            self.parent,
        )
        with patch(
            "ctr_platform.experiment.Consumer", side_effect=RuntimeError("client unavailable")
        ):
            monitor._run()
        self.assertEqual(monitor.sample_count, 0)
        self.assertEqual(monitor.complete_lag_samples, 0)
        self.assertIn("client unavailable", monitor.errors[0])


class DiagnosticCoverageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "worker-telemetry.jsonl"
        ExperimentTests.write_diagnostics(self.path, 123, "bundle")
        self.records = [json.loads(line) for line in self.path.read_text().splitlines()]

    def inspect(self):
        from ctr_platform.experiment import _inspect_worker_diagnostics

        return _inspect_worker_diagnostics(
            self.path, pid=123, bundle_id="bundle", require_native_stats=True
        )

    def test_committed_batches_and_both_native_roles_are_required_not_just_a_file(self):
        result = self.inspect()
        self.assertTrue(result["valid"])
        self.assertEqual(result["committed_batches"], 1)
        self.assertEqual(result["consumed_count"], 1)
        self.assertEqual(result["native_counts"], {"producer": 1, "consumer": 1})
        self.path.write_text("")
        result = self.inspect()
        self.assertFalse(result["valid"])
        self.assertTrue(result["errors"])

    def test_missing_roles_bad_identity_sequences_counts_and_omissions_invalidate_coverage(self):
        for defect in (
            "role",
            "pid",
            "bundle",
            "sequence",
            "duplicate_sequence",
            "outcomes",
            "callbacks",
            "failed",
            "omitted",
            "consumed_bool",
            "consume_missing",
            "consume_backward",
            "consume_duration",
            "callback_time",
            "prediction_time",
            "native_fields",
            "native_inf",
        ):
            with self.subTest(defect=defect):
                records = json.loads(json.dumps(self.records))
                if defect == "role":
                    records.pop()
                elif defect == "pid":
                    records[0]["pid"] = 999
                elif defect == "bundle":
                    records[0]["bundle_id"] = "wrong"
                elif defect == "sequence":
                    records[0]["batch_sequence"] = 2
                elif defect == "duplicate_sequence":
                    records.append(records[0])
                elif defect == "outcomes":
                    records[0]["outcomes"]["scored"] = 0
                elif defect == "callbacks":
                    records[0]["delivery_callbacks"]["error_count"] = 1
                elif defect == "failed":
                    records[0]["status"] = "failed"
                elif defect == "omitted":
                    records[1]["brokers_omitted"] = 1
                elif defect == "consumed_bool":
                    records[0]["outcomes"]["consumed"] = True
                elif defect == "consume_missing":
                    del records[0]["consume_return_ns"]
                elif defect == "consume_backward":
                    records[0]["consume_start_ns"] = 21
                elif defect == "consume_duration":
                    records[0]["consume_duration_ns"] = 11
                elif defect == "callback_time":
                    records[0]["delivery_callbacks"]["last_observed_ns"] = 100
                elif defect == "prediction_time":
                    records[0]["prediction"]["transform_total_ns"] = -1
                elif defect == "native_fields":
                    del records[1]["client"]["type"]
                else:
                    records[1]["client"]["replyq"] = float("inf")
                self.path.write_text("".join(json.dumps(record) + "\n" for record in records))
                result = self.inspect()
                self.assertFalse(result["valid"])
                self.assertTrue(result["errors"])
                if defect == "sequence":
                    self.assertTrue(result["errors"][0].startswith("line 1:"))

    def test_missing_oversized_or_malformed_tail_cannot_pass_structural_coverage(self):
        self.path.unlink()
        self.assertFalse(self.inspect()["valid"])
        self.path.write_bytes(b"x" * 1_048_577 + b"\n")
        self.assertFalse(self.inspect()["valid"])
        self.path.write_text(
            "".join(json.dumps(record) + "\n" for record in self.records) + "{broken\n"
        )
        result = self.inspect()
        self.assertFalse(result["valid"])
        self.assertTrue(result["errors"])


class LagSnapshotTests(unittest.TestCase):
    def clients(self):
        observer, admin = Mock(), Mock()
        observer.committed.return_value = [
            TopicPartition("requests", part, 5) for part in range(12)
        ]
        maps = []
        for offset in (2, 20):
            mapping = {}
            for part in range(12):
                future = Future()
                future.set_result(SimpleNamespace(offset=offset))
                mapping[TopicPartition("requests", part)] = future
            maps.append(mapping)
        admin.list_offsets.side_effect = maps
        return observer, admin, maps

    def test_two_fresh_admin_maps_cover_every_partition_without_observer_join(self):
        from ctr_platform.experiment import _fresh_lag_snapshot

        observer, admin, _maps = self.clients()
        report = _fresh_lag_snapshot(observer, admin, "requests")
        self.assertTrue(report["lag_sample_complete"])
        self.assertEqual(len(report["partitions"]), 12)
        self.assertEqual(report["total_committed_lag"], 180)
        self.assertLessEqual(report["lag_query_span_ns"], 2_000_000_000)
        self.assertEqual(admin.list_offsets.call_count, 2)
        for call, spec in zip(
            admin.list_offsets.call_args_list,
            (OffsetSpec.earliest(), OffsetSpec.latest()),
            strict=True,
        ):
            self.assertEqual(
                {(part.topic, part.partition) for part in call.args[0]},
                {("requests", part) for part in range(12)},
            )
            self.assertTrue(all(value is spec for value in call.args[0].values()))
            self.assertLessEqual(call.kwargs["request_timeout"], 2)
        for method in (
            observer.get_watermark_offsets,
            observer.subscribe,
            observer.assign,
            observer.poll,
        ):
            method.assert_not_called()

    def test_missing_foreign_or_duplicate_partition_coordinates_are_not_partial_success(self):
        from ctr_platform.experiment import _fresh_lag_snapshot

        for defect in ("missing", "foreign", "duplicate_commit"):
            with self.subTest(defect=defect):
                observer, admin, maps = self.clients()
                if defect == "missing":
                    del maps[1][next(iter(maps[1]))]
                elif defect == "foreign":
                    future = maps[0].pop(next(iter(maps[0])))
                    maps[0][TopicPartition("production", 0)] = future
                else:
                    observer.committed.return_value[-1] = observer.committed.return_value[0]
                with self.assertRaisesRegex((ValueError, RuntimeError), "partition|coordinate"):
                    _fresh_lag_snapshot(observer, admin, "requests")

    def test_per_partition_failure_and_inconsistent_offsets_are_not_zero_lag(self):
        from ctr_platform.experiment import _fresh_lag_snapshot

        for defect in ("future_failure", "low_above_high", "committed_above_high"):
            with self.subTest(defect=defect):
                observer, admin, maps = self.clients()
                if defect == "future_failure":
                    failed = Future()
                    failed.set_exception(RuntimeError("partition unavailable"))
                    maps[1][next(iter(maps[1]))] = failed
                elif defect == "low_above_high":
                    failed = Future()
                    failed.set_result(SimpleNamespace(offset=21))
                    maps[0][next(iter(maps[0]))] = failed
                else:
                    observer.committed.return_value[0] = TopicPartition("requests", 0, 21)
                with self.assertRaises((ValueError, RuntimeError)):
                    _fresh_lag_snapshot(observer, admin, "requests")

    def test_all_future_waits_share_one_shrinking_two_second_budget(self):
        from ctr_platform.experiment import _fresh_lag_snapshot

        observer, admin, maps = self.clients()
        clock = [10_000_000_000]
        timeouts = []

        class Pending:
            def __init__(self, ready_at, offset):
                self.ready_at, self.offset = ready_at, offset

            def result(self, timeout):
                timeouts.append(timeout)
                wait_ns = max(0, self.ready_at - clock[0])
                if wait_ns > round(timeout * 1e9):
                    clock[0] += round(timeout * 1e9)
                    raise TimeoutError("shared deadline exhausted")
                clock[0] += wait_ns
                return SimpleNamespace(offset=self.offset)

        maps[0][next(iter(maps[0]))] = Pending(11_500_000_000, 2)
        maps[1][next(iter(maps[1]))] = Pending(12_100_000_000, 20)
        with self.assertRaises(TimeoutError):
            _fresh_lag_snapshot(observer, admin, "requests", clock_ns=lambda: clock[0])
        self.assertEqual(clock[0], 12_000_000_000)
        self.assertEqual(timeouts, [2.0, 0.5])


class LinuxPlacementTests(unittest.TestCase):
    @staticmethod
    def broker_evidence():
        return {
            "format_version": 1,
            "bootstrap_servers": "kafka:19092",
            "image_digest": "apache/kafka@sha256:" + "a" * 64,
            "compose_configuration": {"services": {"kafka": {"image": "pinned"}}},
            "resources": {
                role: {"cpuset_cpus": "0,2", "cpu_max": "200000 100000", "memory_max": "2147483648"}
                for role in ("broker", "runner")
            },
            "inspect": {"actual": "retained"},
        }

    def test_malformed_overlapping_and_oversized_cpu_lists_fail_before_kernel_use(self):
        self.assertEqual([0, 1, 2, 4, 6, 7], experiment_module._parse_cpu_ids("0-2,4,6-7\n"))
        cases = (
            ("empty", ""),
            ("boolean", True),
            ("nontext", [0, 2]),
            ("duplicate", "0,0"),
            ("overlap", "0-3,2"),
            ("reverse", "3-1"),
            ("negative", "-1"),
            ("bad_separator", "0,,2"),
            ("nonfinite", "NaN"),
            ("fraction", "1.5"),
            ("too_high_id", "65536"),
            ("too_wide_range", "0-4096"),
            ("too_many_union_ids", "0-2047,4096-6143,8192"),
            ("too_long", "0" * 65537),
        )
        for name, value in cases:
            with self.subTest(case=name), self.assertRaises(ValueError):
                experiment_module._parse_cpu_ids(value)

    def test_only_explicit_linux_budget_can_widen_the_original_mask(self):
        declared = "0,2,4,6,8,10,12,14"
        with (
            patch("ctr_platform.experiment._is_linux", return_value=True),
            patch.dict(os.environ, {"CTR_REFERENCE_CPU_IDS": declared}),
            patch("ctr_platform.experiment._effective_cpuset", return_value="0-15"),
        ):
            budget = experiment_module._reference_cpu_budget([8, 10, 12, 14])
            self.assertEqual([0, 2, 4, 6, 8, 10, 12, 14], budget["available_ids"])
        with (
            patch("ctr_platform.experiment._is_linux", return_value=False),
            patch.dict(os.environ, {"CTR_REFERENCE_CPU_IDS": declared}),
            patch("ctr_platform.experiment._effective_cpuset") as read,
        ):
            budget = experiment_module._reference_cpu_budget([8, 10, 12, 14])
            self.assertEqual([8, 10, 12, 14], budget["available_ids"])
            read.assert_not_called()
        with (
            patch("ctr_platform.experiment._is_linux", return_value=True),
            patch.dict(os.environ, {}, clear=True),
            patch("ctr_platform.experiment._effective_cpuset") as read,
        ):
            self.assertEqual([8], experiment_module._reference_cpu_budget([8])["available_ids"])
            read.assert_not_called()

    def test_declared_budget_outside_cgroup_or_parent_outside_budget_fails(self):
        with (
            patch("ctr_platform.experiment._is_linux", return_value=True),
            patch.dict(os.environ, {"CTR_REFERENCE_CPU_IDS": "0,2,8"}),
            patch("ctr_platform.experiment._effective_cpuset", return_value="0-7"),
        ):
            with self.assertRaisesRegex(ValueError, "cgroup"):
                experiment_module._reference_cpu_budget([0])
        with (
            patch("ctr_platform.experiment._is_linux", return_value=True),
            patch.dict(os.environ, {"CTR_REFERENCE_CPU_IDS": "0,2"}),
            patch("ctr_platform.experiment._effective_cpuset", return_value="0-7"),
        ):
            with self.assertRaisesRegex(ValueError, "parent"):
                experiment_module._reference_cpu_budget([4])

    def test_all_live_tids_must_match_and_churn_is_not_silently_omitted(self):
        process = SimpleNamespace(pid=100)
        with (
            patch("ctr_platform.experiment._thread_ids", side_effect=[{100, 101}, {100, 101}]),
            patch(
                "ctr_platform.experiment.os.sched_getaffinity",
                create=True,
                side_effect=[{0, 2}, {0, 2}],
            ),
        ):
            report = experiment_module._verify_thread_affinity(process, [0, 2])
            self.assertEqual({"100": [0, 2], "101": [0, 2]}, report["tids"])
        with (
            patch("ctr_platform.experiment._thread_ids", return_value={100, 101}),
            patch(
                "ctr_platform.experiment.os.sched_getaffinity",
                create=True,
                side_effect=[{0, 2}, {0, 1, 2, 3}],
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "TID"):
                experiment_module._verify_thread_affinity(process, [0, 2])
        with (
            patch("ctr_platform.experiment._thread_ids", side_effect=[{100}, {100, 101}] * 3),
            patch("ctr_platform.experiment.os.sched_getaffinity", create=True, return_value={0, 2}),
        ):
            with self.assertRaisesRegex(RuntimeError, "stable"):
                experiment_module._verify_thread_affinity(process, [0, 2])

    def test_broker_capture_hash_and_endpoint_resource_validation(self):
        evidence = self.broker_evidence()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "broker.json"
            path.write_text(json.dumps(evidence))
            payload, digest = experiment_module._read_broker_environment(path, "kafka:19092")
            self.assertEqual(file_sha256(path), digest)
            self.assertEqual(evidence, payload)
            with self.assertRaisesRegex(ValueError, "bootstrap"):
                experiment_module._read_broker_environment(path, "127.0.0.1:9092")
            evidence["resources"]["runner"]["cpu_max"] = "not captured"
            path.write_text(json.dumps(evidence))
            with self.assertRaises(ValueError):
                experiment_module._read_broker_environment(path, "kafka:19092")

    def test_broker_schema_cannot_substitute_booleans_or_empty_unpinned_evidence(self):
        cases = (
            ("format_version", True),
            ("format_version", 1.0),
            ("format_version", 2),
            ("image_digest", ""),
            ("image_digest", "sha256:abc"),
            ("image_digest", "sha256:" + "A" * 64),
            ("image_digest", True),
            ("compose_configuration", {}),
            ("compose_configuration", []),
            ("compose_configuration", "captured"),
            ("resources", None),
            ("resources", []),
            ("resources", {}),
            ("resources", {"broker": True, "runner": {}}),
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "broker.json"
            for number, (field, value) in enumerate(cases):
                with self.subTest(case=number):
                    evidence = self.broker_evidence()
                    evidence[field] = value
                    path.write_text(json.dumps(evidence), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        experiment_module._read_broker_environment(path, "kafka:19092")
            for field in ("resources", "compose_configuration", "image_digest"):
                evidence = self.broker_evidence()
                del evidence[field]
                path.write_text(json.dumps(evidence), encoding="utf-8")
                with self.subTest(missing=field), self.assertRaises(ValueError):
                    experiment_module._read_broker_environment(path, "kafka:19092")
            for raw in (
                b'{"format_version":1,"format_version":1}',
                b'{"format_version":NaN}',
                b"not JSON",
            ):
                path.write_bytes(raw)
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    experiment_module._read_broker_environment(path, "kafka:19092")

    def test_both_resource_roles_require_exact_cpu_and_memory_capture_strings(self):
        cases = (
            ("cpuset_cpus", True),
            ("cpuset_cpus", ""),
            ("cpuset_cpus", "0,0"),
            ("cpu_max", True),
            ("cpu_max", 200000),
            ("cpu_max", "0 100000"),
            ("cpu_max", "200000 0"),
            ("cpu_max", "200000"),
            ("cpu_max", "200000 100000 extra"),
            ("cpu_max", "max NaN"),
            ("cpu_max", "1.5 100000"),
            ("cpu_max", "Infinity 100000"),
            ("memory_max", True),
            ("memory_max", 2147483648),
            ("memory_max", "0"),
            ("memory_max", "-1"),
            ("memory_max", "1.5"),
            ("memory_max", "NaN"),
            ("memory_max", None),
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "broker.json"
            for role in ("broker", "runner"):
                for number, (field, value) in enumerate(cases):
                    evidence = self.broker_evidence()
                    evidence["resources"][role][field] = value
                    path.write_text(json.dumps(evidence), encoding="utf-8")
                    with self.subTest(role=role, case=number), self.assertRaises(ValueError):
                        experiment_module._read_broker_environment(path, "kafka:19092")
            # Kernel 'max' must remain visible as unbounded evidence, not be
            # converted into an invented quota. Reference preflight checks its
            # desired finite limits separately.
            evidence = self.broker_evidence()
            evidence["resources"]["runner"].update(cpu_max="max 100000", memory_max="max")
            path.write_text(json.dumps(evidence), encoding="utf-8")
            actual, _ = experiment_module._read_broker_environment(path, "kafka:19092")
            self.assertEqual("max", actual["resources"]["runner"]["memory_max"])
            evidence["unused_inspect_field"] = float("nan")
            path.write_text(json.dumps(evidence), encoding="utf-8")
            with self.assertRaises(ValueError):
                experiment_module._read_broker_environment(path, "kafka:19092")

    def test_oversized_capture_is_rejected_before_parsing_and_after_file_growth(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "broker.json"
            path.write_bytes(b" " * (4_194_304 + 1))
            with patch(
                "ctr_platform.experiment.Path.read_bytes",
                side_effect=AssertionError("oversized read"),
            ):
                with self.assertRaisesRegex(ValueError, "4 MiB"):
                    experiment_module._read_broker_environment(path, "kafka:19092")
            # A capture that grows after stat must still fail its post-read
            # bound rather than enter JSON parsing or become trusted evidence.
            with patch(
                "ctr_platform.experiment.Path.stat", return_value=SimpleNamespace(st_size=0)
            ):
                with self.assertRaisesRegex(ValueError, "4 MiB"):
                    experiment_module._read_broker_environment(path, "kafka:19092")

    def test_empty_tid_sets_fail_and_disappearing_tids_require_a_fresh_complete_snapshot(self):
        process = SimpleNamespace(pid=100)
        with (
            patch("ctr_platform.experiment._thread_ids", return_value=set()),
            patch("ctr_platform.experiment.os.sched_getaffinity", create=True) as affinity,
        ):
            with self.assertRaisesRegex(RuntimeError, "no live TIDs"):
                experiment_module._verify_thread_affinity(process, [0, 2])
            affinity.assert_not_called()
        with patch("ctr_platform.experiment._thread_ids") as tids:
            with self.assertRaisesRegex(RuntimeError, "effective mask"):
                experiment_module._verify_thread_affinity(process, [])
            tids.assert_not_called()
        with (
            patch(
                "ctr_platform.experiment._thread_ids", side_effect=[{100, 101}, {100}, {100}, {100}]
            ),
            patch(
                "ctr_platform.experiment.os.sched_getaffinity",
                create=True,
                side_effect=[{0, 2}, ProcessLookupError("exited TID"), {0, 2}],
            ) as affinity,
        ):
            actual = experiment_module._verify_thread_affinity(process, [0, 2])
        self.assertEqual({"100": [0, 2]}, actual["tids"])
        self.assertEqual(3, affinity.call_count)


if __name__ == "__main__":
    unittest.main()
