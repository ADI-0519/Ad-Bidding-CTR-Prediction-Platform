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

from ctr_platform.experiment import (
    _ResourceMonitor,
    _stop_children,
    _verified_worker,
    _wait_for_ready,
    run_experiment,
)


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
            return child

        def process(pid=None):
            pid = os.getpid() if pid is None else pid
            if pid not in self.handles:
                self.handles[pid] = Process(pid, registry=self.handles)
            return self.handles[pid]

        self.spawn = self._patch("ctr_platform.experiment.subprocess.Popen", side_effect=spawn)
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

    def test_shared_worker_mask_and_source_affinity_are_recorded_and_restored(self):
        result = self.experiment(workers=2, worker_cpu_ids=[0, 1], source_cpu_ids=[2, 3])
        self.assertEqual(self.parent.affinity, [0, 1, 2, 3])
        self.assertEqual(
            [self.handles[child.pid].affinity for child in self.children], [[0, 1], [0, 1]]
        )
        self.assertTrue(all(child.waited for child in self.children))
        self.assertFalse(any(child.terminated for child in self.children))
        self.assertTrue(result["claim_valid"])
        for command, kwargs in self.commands:
            self.assertIn("--stop-file", command)
            self.assertEqual(kwargs["env"]["OMP_NUM_THREADS"], "1")
            self.assertEqual(kwargs["env"]["OPENBLAS_NUM_THREADS"], "1")
            self.assertFalse(kwargs.get("shell", False))
        self.assertTrue((self.root / "experiment" / "stop").exists())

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

    def test_resource_monitor_watchdog_reports_thread_that_did_not_stop(self):
        monitor = _ResourceMonitor(
            self.root / "resources.jsonl", "127.0.0.1:9092", "group", "requests", [], self.parent
        )
        monitor._thread = Mock()
        monitor._thread.is_alive.return_value = True
        with self.assertRaisesRegex(RuntimeError, "did not stop"):
            monitor.finish()
        self.assertTrue(monitor._stop.is_set())
        monitor._thread.join.assert_called_once_with(timeout=6)

    def test_partial_lag_monitor_sample_is_retained_without_joining_worker_group(self):
        monitor = _ResourceMonitor(
            self.root / "partial-resources.jsonl",
            "127.0.0.1:9092",
            "group",
            "requests",
            [Process(102)],
            self.parent,
        )
        observer = Mock()
        observer.committed.return_value = [
            SimpleNamespace(topic="requests", partition=part, offset=4, error=None)
            for part in range(12)
        ]

        def highwater(*_args, **_kwargs):
            monitor._stop.set()
            return 0, 10

        observer.get_watermark_offsets.side_effect = highwater
        with patch("ctr_platform.experiment.Consumer", return_value=observer):
            monitor._run()
        self.assertEqual(monitor.sample_count, 1)
        self.assertEqual(monitor.complete_lag_samples, 0)
        sample = json.loads(monitor.path.read_text())
        self.assertFalse(sample["lag_sample_complete"])
        self.assertEqual(sample["workers"][0]["pid"], 102)
        for method in (observer.subscribe, observer.assign, observer.poll):
            method.assert_not_called()
        observer.close.assert_called_once()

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
        with patch("ctr_platform.experiment.Consumer", return_value=observer):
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


if __name__ == "__main__":
    unittest.main()
