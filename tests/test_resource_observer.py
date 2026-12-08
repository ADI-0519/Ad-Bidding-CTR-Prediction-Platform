"""Owned spawn supervisor contracts; lifecycle doubles are not Kafka evidence."""

import json
import multiprocessing
import os
import threading
import time
from types import SimpleNamespace

import pytest

from ctr_platform.resource_observer import (
    ProcessIdentity,
    ProcessResourceMonitor,
    validate_resource_monitor_mode,
)


@pytest.mark.parametrize("value", [None, True, "fork", "process ", 1])
def test_invalid_mode_is_not_silently_defaulted(value):
    with pytest.raises(ValueError):
        validate_resource_monitor_mode(value)


def test_mode_and_process_identity_are_strict_immutable_control_data():
    assert validate_resource_monitor_mode("thread") == "thread"
    assert validate_resource_monitor_mode("process") == "process"
    for pid, created in ((True, 1.0), (0, 1.0), (1, True), (1, float("nan"))):
        with pytest.raises(ValueError):
            ProcessIdentity(pid, created)
    identity = ProcessIdentity(123, 1000.25)
    with pytest.raises(AttributeError):
        identity.pid = 456


class Handle:
    def __init__(self, pid=4242, created=1000.25):
        self.pid, self.created = pid, created

    def create_time(self):
        return self.created

    def is_running(self):
        return True

    def cpu_affinity(self, values=None):
        return [0, 1]

    def cpu_times(self):
        return SimpleNamespace(user=0.1, system=0.2)

    def memory_info(self):
        return SimpleNamespace(rss=1024)


class Event:
    def __init__(self):
        self.set_called = False

    def set(self):
        self.set_called = True

    def is_set(self):
        return self.set_called


class Connection:
    def __init__(self, context):
        self.context, self.closed = context, False

    def poll(self, _timeout=0):
        return bool(self.context.messages)

    def recv_bytes(self, maxlength):
        self.context.receive_limits.append(maxlength)
        raw = self.context.messages.pop(0)
        if isinstance(raw, BaseException):
            raise raw
        if len(raw) > maxlength:
            raise OSError("oversized message")
        if json.loads(raw).get("kind") == "final":
            self.context.final_received = True
            if self.context.mode == "exited_final":
                self.context.child.alive, self.context.child.exitcode = False, 0
        return raw

    def close(self):
        self.closed = True


class Child:
    def __init__(self, context, *, target, args, **_kwargs):
        self.context, self.args, self.target = context, args, target
        self.pid, self.exitcode, self.alive = 4242, None, False
        self.terminated = self.killed = self.joins = 0

    def start(self):
        self.alive = True
        if self.context.mode == "startup_fatal":
            raise self.context.primary
        config = self.args[0]
        base = {
            "format_version": 1,
            "pid": self.pid,
            "created_at": 1000.25,
            "source_hashes": config["source_hashes"],
            "affinity": [0, 1],
            "inherited_affinity": [0, 1],
        }
        ready = {
            **base,
            "kind": "ready",
            "sample_count": 1,
            "complete_lag_samples": 1,
            "errors": [],
            "error_count": 0,
            "errors_omitted": 0,
        }
        final = {
            **base,
            "kind": "final",
            "sample_count": 2,
            "complete_lag_samples": 2,
            "errors": [],
            "error_count": 0,
            "errors_omitted": 0,
            "stopped_cleanly": True,
            "observer": {"pid": self.pid, "cpu_seconds": 0.1, "rss_bytes": 1024},
        }
        mode = self.context.mode
        if mode == "no_ready":
            self.context.messages = []
        elif mode == "oversized":
            self.context.messages = [b"x" * 65537]
        elif mode == "malformed":
            self.context.messages = [b"{bad-json"]
        else:
            if mode == "wrong_pid":
                ready["pid"] += 1
            if mode == "wrong_hash":
                ready["source_hashes"] = {"tampered": "0" * 64}
            if mode == "final_error":
                final.update(errors=["sampler failed"], error_count=1, stopped_cleanly=False)
            if mode == "bool_counters":
                final.update(error_count=False, errors_omitted=False)
            if mode == "recoverable_status":
                ready.update(errors=["temporary row error"], error_count=1)
                final.update(errors=["temporary row error"], error_count=1, stopped_cleanly=False)
            self.context.messages = [
                json.dumps(ready).encode(),
                EOFError() if mode == "missing_final" else json.dumps(final).encode(),
            ]

    def is_alive(self):
        return self.alive

    def join(self, _timeout=None):
        self.joins += 1
        if self.context.final_received and self.context.mode != "stubborn":
            self.alive = False
            self.exitcode = 2 if self.context.mode == "nonzero_exit" else 0

    def terminate(self):
        self.terminated += 1
        if self.context.mode == "startup_fatal":
            raise OSError("controlled termination failure")
        if self.context.mode == "stubborn":
            return
        self.alive, self.exitcode = False, -15

    def kill(self):
        self.killed += 1
        if self.context.mode == "stubborn":
            return
        self.alive, self.exitcode = False, -9


class Context:
    def __init__(self, mode="valid"):
        self.mode, self.messages = mode, []
        self.receive_limits, self.final_received = [], False
        self.stop = Event()

        class PrimaryFatal(BaseException):
            pass

        self.primary = PrimaryFatal("original startup failure")

    def Event(self):
        return self.stop

    def Pipe(self, *, duplex):
        assert duplex is False
        self.receiver, self.sender = Connection(self), Connection(self)
        return self.receiver, self.sender

    def Process(self, **kwargs):
        self.child = Child(self, **kwargs)
        return self.child


def monitor(tmp_path, monkeypatch, mode="valid"):
    from ctr_platform import resource_observer

    monkeypatch.setattr(resource_observer, "_lookup_process", lambda pid: Handle(pid))
    context = Context(mode)
    observer = ProcessResourceMonitor(
        tmp_path / "resources.jsonl",
        "broker:9092",
        "group",
        "input",
        [ProcessIdentity(200, 1000.25)],
        ProcessIdentity(100, 1000.25),
        source_mask=[0, 1],
        ready_timeout_s=0.01,
        finish_timeout_s=0.01,
        _context=context,
    )
    return observer, context


def test_ready_and_final_are_validated_and_final_is_read_before_join(tmp_path, monkeypatch):
    observer, context = monitor(tmp_path, monkeypatch)
    observer.start()
    assert observer.observer_identity == ProcessIdentity(4242, 1000.25)
    assert observer.metadata["pid"] == 4242 and observer.metadata["created_at"] == 1000.25
    observer.finish()
    assert context.final_received and context.child.joins > 0
    assert context.stop.set_called and not context.child.is_alive()
    assert observer.sample_count == observer.complete_lag_samples == 2
    assert not observer.errors
    assert all(limit == 65536 for limit in context.receive_limits)
    assert context.receiver.closed and context.sender.closed


def test_runtime_mask_expectations_are_copied_into_bounded_spawn_config(tmp_path):
    source_mask, worker_masks = [0, 1], [[2, 3]]
    observer = ProcessResourceMonitor(
        tmp_path / "resources.jsonl",
        "unused",
        "group",
        "topic",
        [ProcessIdentity(200, 1000.25)],
        ProcessIdentity(100, 1000.25),
        source_mask=[0, 1],
        expected_source_mask=source_mask,
        expected_worker_masks=worker_masks,
        _context=Context(),
    )
    source_mask.append(9)
    worker_masks[0].append(9)
    assert observer._config["expected_source_mask"] == [0, 1]
    assert observer._config["expected_worker_masks"] == [[2, 3]]


@pytest.mark.parametrize(
    "expectations",
    [
        {"expected_source_mask": []},
        {"expected_source_mask": [True]},
        {"expected_worker_masks": []},
        {"expected_worker_masks": [[0, 0]]},
        {"expected_worker_masks": [[0], [1]]},
        {"expected_worker_masks": [[65536]]},
    ],
)
def test_invalid_runtime_mask_expectations_fail_before_spawn(tmp_path, expectations):
    context = Context()
    with pytest.raises(ValueError):
        ProcessResourceMonitor(
            tmp_path / "resources.jsonl",
            "unused",
            "group",
            "topic",
            [ProcessIdentity(200, 1000.25)],
            ProcessIdentity(100, 1000.25),
            source_mask=[0, 1],
            _context=context,
            **expectations,
        )
    assert not hasattr(context, "child")


@pytest.mark.parametrize("mode", ["no_ready", "oversized", "malformed", "wrong_pid", "wrong_hash"])
def test_failed_start_never_leaves_owned_child_running(tmp_path, monkeypatch, mode):
    observer, context = monitor(tmp_path, monkeypatch, mode)
    with pytest.raises((RuntimeError, ValueError, OSError, EOFError)):
        observer.start()
    assert context.stop.set_called and not context.child.is_alive()
    assert observer.errors


@pytest.mark.parametrize("mode", ["missing_final", "final_error", "nonzero_exit"])
def test_startup_success_cannot_hide_failed_or_missing_terminal_evidence(
    tmp_path, monkeypatch, mode
):
    observer, context = monitor(tmp_path, monkeypatch, mode)
    observer.start()
    with pytest.raises((RuntimeError, ValueError, OSError, EOFError)):
        observer.finish()
    assert not context.child.is_alive() and observer.errors


def test_normal_child_exit_before_final_receive_uses_verified_cached_identity(
    tmp_path, monkeypatch
):
    from ctr_platform import resource_observer

    observer, context = monitor(tmp_path, monkeypatch, "exited_final")

    def live_lookup(pid):
        handle = Handle(pid)
        handle.is_running = lambda: context.child.is_alive()
        return handle

    monkeypatch.setattr(resource_observer, "_lookup_process", live_lookup)
    observer.start()
    observer.finish()
    assert observer.metadata["exitcode"] == 0 and not observer.errors


def test_boolean_error_counters_cannot_masquerade_as_zero(tmp_path, monkeypatch):
    observer, context = monitor(tmp_path, monkeypatch, "bool_counters")
    observer.start()
    with pytest.raises((RuntimeError, ValueError)):
        observer.finish()
    assert not context.child.is_alive() and observer.errors


def test_ready_and_final_error_history_is_not_double_counted(tmp_path, monkeypatch):
    observer, _context = monitor(tmp_path, monkeypatch, "recoverable_status")
    observer.start()
    assert observer.errors.count("temporary row error") == 1
    with pytest.raises(RuntimeError):
        observer.finish()
    assert observer.errors.count("temporary row error") == 1


def test_cleanup_failures_do_not_mask_original_startup_base_exception(tmp_path, monkeypatch):
    observer, context = monitor(tmp_path, monkeypatch, "startup_fatal")
    with pytest.raises(BaseException) as captured:
        observer.start()
    assert captured.value is context.primary
    assert context.child.killed == 1 and not context.child.is_alive()


def test_truly_unreaped_child_raises_fatal_not_an_ordinary_case_failure(tmp_path, monkeypatch):
    observer, context = monitor(tmp_path, monkeypatch, "stubborn")
    observer.start()
    with pytest.raises(BaseException) as captured:
        observer.finish()
    assert type(captured.value).__name__ == "FatalResourceObserverCleanupError"
    assert context.child.terminated == context.child.killed == 1
    assert observer.metadata["unreaped"] is True


def test_child_continues_recoverable_sampler_error_and_retains_terminal_invalidity(
    tmp_path, monkeypatch
):
    from ctr_platform import resource_observer
    from ctr_platform.artifacts import canonical_json

    class RecoveringSampler:
        def __init__(self, path, *_args, **_kwargs):
            self.path, self.errors = path, ["temporary row error"]
            self.sample_count, self.complete_lag_samples = 0, 0
            self.live = True
            self._thread = SimpleNamespace(is_alive=lambda: self.live)

        def start(self):
            self.stream = self.path.open("xb")
            self.row(False)

        def row(self, complete):
            self.stream.write(canonical_json({"lag_sample_complete": complete}) + b"\n")
            self.stream.flush()
            self.sample_count += 1
            self.complete_lag_samples += int(complete)

        def finish(self):
            self.stream.close()
            self.live = False

    samplers, sampler_kwargs = [], []

    def factory(*args, **kwargs):
        sampler_kwargs.append(kwargs)
        sampler = RecoveringSampler(*args, **kwargs)
        samplers.append(sampler)
        return sampler

    class Stop(Event):
        def wait(self, _timeout):
            samplers[0].row(True)
            if samplers[0].sample_count >= 4:
                self.set()

    class Sender:
        def __init__(self):
            self.messages = []

        def send_bytes(self, raw):
            self.messages.append(json.loads(raw))

        def close(self):
            pass

    monkeypatch.setattr(resource_observer, "_lookup_process", lambda pid: Handle(pid))
    monkeypatch.setattr(
        resource_observer.multiprocessing,
        "parent_process",
        lambda: SimpleNamespace(pid=100, is_alive=lambda: True),
    )
    config = {
        "path": str(tmp_path / "child.jsonl"),
        "bootstrap": "unused",
        "group": "group",
        "topic": "topic",
        "source": {"pid": 100, "created_at": 1000.25},
        "workers": [{"pid": 200, "created_at": 1000.25}],
        "source_mask": [0, 1],
        "expected_source_mask": [0, 1],
        "expected_worker_masks": [[2, 3]],
        "source_hashes": resource_observer._source_hashes(),
        "ready_timeout_s": 1,
    }
    sender = Sender()
    with pytest.raises(SystemExit) as stopped:
        resource_observer._child_entry(config, Stop(), sender, factory)
    assert stopped.value.code == 1
    assert [message["kind"] for message in sender.messages] == ["ready", "final"]
    final = sender.messages[-1]
    assert final["sample_count"] == 4 and final["complete_lag_samples"] == 3
    assert final["errors"] == ["temporary row error"] and final["error_count"] == 1
    assert final["stopped_cleanly"] is False
    assert sampler_kwargs[0]["expected_source_mask"] == [0, 1]
    assert sampler_kwargs[0]["expected_worker_masks"] == [[2, 3]]
    assert sampler_kwargs[0]["expected_observer_mask"] == [0, 1]


def _idle_worker(stop):
    stop.wait(20)


class _SpawnSampler:
    """Importable real-spawn lifecycle fixture, deliberately no lag/Kafka work."""

    def __init__(
        self, path, _bootstrap, _group, _topic, _workers, _source, *, observer_process, **_kwargs
    ):
        self.path, self.observer = path, observer_process
        self.errors, self.sample_count, self.complete_lag_samples = [], 0, 0
        self.stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        try:
            with self.path.open("xb") as stream:
                while not self.stop.is_set():
                    stream.write(
                        json.dumps({"fixture_only": True, "observer_pid": os.getpid()}).encode()
                        + b"\n"
                    )
                    stream.flush()
                    self.sample_count += 1
                    self.complete_lag_samples += 1
                    self.stop.wait(0.01)
        except Exception as error:
            self.errors.append(str(error))

    def finish(self):
        self.stop.set()
        self._thread.join(timeout=1)
        if self._thread.is_alive():
            raise RuntimeError("fixture sampler did not stop")


def test_real_spawn_uses_actual_pid_and_closed_status_without_kafka(tmp_path):
    import psutil

    context = multiprocessing.get_context("spawn")
    stop = context.Event()
    worker = context.Process(target=_idle_worker, args=(stop,), daemon=True)
    worker.start()
    observer = None
    try:
        source = psutil.Process()
        worker_handle = psutil.Process(worker.pid)
        observer = ProcessResourceMonitor(
            tmp_path / "spawn-resources.jsonl",
            "unused",
            "unused",
            "unused",
            [ProcessIdentity.from_process(worker_handle)],
            ProcessIdentity.from_process(source),
            source_mask=source.cpu_affinity(),
            ready_timeout_s=15,
            finish_timeout_s=3,
            _sampler_factory=_SpawnSampler,
        )
        observer.start()
        identity = observer.observer_identity
        assert identity.pid not in {os.getpid(), worker.pid}
        time.sleep(0.03)
        observer.finish()
        assert observer.metadata["exitcode"] == 0 and not observer.errors
        assert observer.metadata["sampler_override"] is True
        assert observer.metadata["final"]["observer"]["pid"] == identity.pid
        assert observer.sample_count >= 1
        rows = [
            json.loads(line)
            for line in (tmp_path / "spawn-resources.jsonl").read_bytes().splitlines()
        ]
        assert rows and all(
            row["fixture_only"] and row["observer_pid"] == identity.pid for row in rows
        )
    finally:
        if observer is not None:
            observer.finish()
        stop.set()
        worker.join(timeout=3)
        if worker.is_alive():
            worker.terminate()
            worker.join(timeout=3)
        assert not worker.is_alive()
