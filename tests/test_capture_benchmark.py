"""Capture component contracts; tiny real files are not throughput evidence."""

import gc
import json
import pstats
import threading
from unittest.mock import patch

import pytest

from ctr_platform.artifacts import canonical_json
from ctr_platform.capture_benchmark import recount_capture, run_capture_benchmark
from ctr_platform.trace_io import AUDIT_WRITER_MODES, AuditTrace


def templates(path):
    path.write_bytes(
        canonical_json(
            {
                "source": {
                    "event_id": "example",
                    "source_id": "criteo/day/shard/1",
                    "phase": "measure",
                    "scheduled_monotonic_ns": 10,
                    "sent_monotonic_ns": 20,
                    "enqueue_error": None,
                },
                "input_ack": {
                    "event_id": "example",
                    "acked_monotonic_ns": 30,
                    "error": None,
                    "source": {"topic": "input", "partition": 0, "offset": 1},
                },
                "result": {
                    "observed_monotonic_ns": 40,
                    "observed_epoch_ns": 50,
                    "payload_b64": "e30=" * 200,
                },
            }
        )
    )
    return path


def run_small(tmp_path, **kwargs):
    fixture = templates(tmp_path / "templates.json")
    options = {"rate": 10, "warmup_seconds": 0, "measure_seconds": 0.3}
    options.update(kwargs)
    return run_capture_benchmark(fixture, tmp_path / "run", **options)


@pytest.mark.parametrize("mode", AUDIT_WRITER_MODES)
def test_real_capture_modes_preserve_physical_triplets_and_cpu_evidence(tmp_path, mode):
    report = run_small(tmp_path, audit_writer_mode=mode)
    assert report["capture_valid"]
    assert report["config"]["physical_rates"] == {"source": 20, "collector": 10}
    assert report["recount"]["kind_counts"] == {"source": 3, "input_ack": 3, "result": 3}
    for role, count in (("source", 6), ("collector", 3)):
        counters = report["roles"][role]
        assert (
            counters["scheduled"],
            counters["admitted"],
            counters["failed"],
            counters["unsent"],
        ) == (count, count, 0, 0)
        assert type(counters["cpu_ns"]) is int and counters["cpu_ns"] >= 0
        assert counters["arrival_fidelity"]["counts"]["scheduled"] == count
    actor_cpu = report["actor"]["cpu_ns"]
    assert (type(actor_cpu) is int and actor_cpu >= 0) if mode == "queued" else actor_cpu is None
    assert report["audit_io"]["capture_complete"]
    assert report["logical"] == {
        "scheduled": 3,
        "complete": 3,
        "partial": 0,
        "failed_without_admission": 0,
        "unsent": 0,
    }
    assert (tmp_path / "run/summary.json").exists()
    with pytest.raises(FileExistsError):
        run_small(tmp_path, audit_writer_mode=mode)


def test_component_reuses_shared_absolute_pacer_for_frames_and_final_boundary(tmp_path):
    from ctr_platform.benchmark import _wait_until

    with patch("ctr_platform.capture_benchmark._wait_until", wraps=_wait_until) as pacer:
        report = run_small(tmp_path)
    assert report["capture_valid"]
    targets = [call.args[0] for call in pacer.call_args_list]
    assert len(targets) == sum(role["scheduled"] for role in report["roles"].values()) + 1
    assert targets[-1] == report["measurement"]["measure_end_ns"]
    assert all(len(call.args) == 2 for call in pacer.call_args_list)


def test_capture_cpu_spans_are_opt_in_and_always_component_diagnostic(tmp_path):
    report = run_small(tmp_path, capture_cpu_spans=True)
    assert report["capture_valid"] and not report["service_rate_evidence_valid"]
    assert report["config"]["capture_cpu_spans"] is True
    evidence = report["capture_cpu_attribution"]
    assert evidence["valid"]
    for role, count in (("source", 6), ("collector", 3)):
        assert evidence["roles"][role]["timed_calls"] == count
        assert evidence["roles"][role]["native_thread_id"] > 0


def test_disabled_capture_cpu_keeps_exact_existing_trace_path(tmp_path):
    from ctr_platform.capture_benchmark import _MeasuredTrace

    assert _MeasuredTrace.write is AuditTrace.write
    with patch(
        "ctr_platform.capture_benchmark.CaptureAttribution",
        side_effect=AssertionError("disabled attribution was allocated"),
    ):
        report = run_small(tmp_path)
    assert report["config"]["capture_cpu_spans"] is False
    assert report["capture_cpu_attribution"] is None


def test_instrumented_trace_delegates_to_actual_super_write_exactly_once(tmp_path):
    from ctr_platform.capture_attribution import CaptureAttribution
    from ctr_platform.capture_benchmark import _CpuMeasuredTrace

    wall, cpu = iter([100, 150]), iter([1000, 1010])
    evidence = CaptureAttribution(
        wall_ns=lambda: next(wall), cpu_ns=lambda: next(cpu), native_id=lambda: 123
    )
    with patch("ctr_platform.capture_benchmark.CaptureAttribution", return_value=evidence):
        trace = _CpuMeasuredTrace(tmp_path, profile=False)
    with patch.object(AuditTrace, "write", return_value="sentinel") as baseline:
        assert trace.write("source", "source", {"event_id": "one"}) == "sentinel"
    baseline.assert_called_once_with("source", "source", {"event_id": "one"})
    assert evidence.summary()["roles"]["source"]["timed_calls"] == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"rate": True},
        {"max_records": 8},
        {"max_records": 1_000_001},
        {"audit_writer_mode": "memory"},
        {"audit_buffer_bytes": True},
        {"profile": 1},
        {"capture_cpu_spans": 1},
        {"profile": True, "profile_role": "actor"},
        {"profile_role": "unknown"},
    ],
)
def test_invalid_preflight_never_creates_partial_generation(tmp_path, kwargs):
    with pytest.raises(ValueError):
        run_small(tmp_path, **kwargs)
    assert not (tmp_path / "run").exists()


def test_fixture_schema_and_finite_metadata_are_checked_before_creation(tmp_path):
    fixture = templates(tmp_path / "templates.json")
    payload = json.loads(fixture.read_bytes())
    payload["source"]["_capture"] = {"index": 0}
    fixture.write_bytes(canonical_json(payload))
    with pytest.raises(ValueError):
        run_capture_benchmark(fixture, tmp_path / "run")
    assert not (tmp_path / "run").exists()
    fixture.write_bytes(b'{"source":{},"source":{},"input_ack":{},"result":{}}')
    with pytest.raises(ValueError):
        run_capture_benchmark(fixture, tmp_path / "duplicate")
    assert not (tmp_path / "duplicate").exists()


def test_nonintegral_logical_phase_is_rejected_before_creating_output(tmp_path):
    fixture = templates(tmp_path / "templates.json")
    for index, phases in enumerate(
        (
            {"warmup_seconds": 0, "measure_seconds": 0.5},
            {"warmup_seconds": 0.5, "measure_seconds": 1},
        )
    ):
        output = tmp_path / f"fraction-{index}"
        with pytest.raises(ValueError, match="whole|integral"):
            run_capture_benchmark(fixture, output, rate=3, **phases)
        assert not output.exists()


def raw_frame(role, index, kind):
    return {
        "kind": kind,
        "example": "kept",
        "_capture": {
            "role": role,
            "index": index,
            "phase": "measure",
            "scheduled_ns": 100 + index,
            "started_ns": 200 + index,
        },
    }


def test_independent_recount_allows_cross_role_order_but_rejects_duplicate_identity(tmp_path):
    rows = [
        raw_frame("collector", 0, "result"),
        raw_frame("source", 0, "source"),
        raw_frame("source", 1, "input_ack"),
    ]
    path = tmp_path / "observations.jsonl"
    path.write_bytes(b"".join(canonical_json(row) + b"\n" for row in rows))
    report = recount_capture(tmp_path, {"source": 2, "collector": 1})
    assert report["valid"] and report["counts"] == {"source": 2, "collector": 1}
    with path.open("ab") as stream:
        stream.write(canonical_json(rows[0]) + b"\n")
    with pytest.raises(ValueError, match="duplicate|order"):
        recount_capture(tmp_path, {"source": 2, "collector": 1})


def test_independent_recount_checks_kind_and_preserved_failed_spools(tmp_path):
    (tmp_path / "source-observations.jsonl").write_bytes(
        canonical_json(raw_frame("source", 0, "source")) + b"\n"
    )
    (tmp_path / "collector-observations.jsonl").write_bytes(
        canonical_json(raw_frame("collector", 0, "result")) + b"\n"
    )
    report = recount_capture(tmp_path, {"source": 2, "collector": 1})
    assert report["counts"] == {"source": 1, "collector": 1}
    assert not report["complete_planned"]
    (tmp_path / "source-observations.jsonl").write_bytes(
        canonical_json(raw_frame("source", 0, "input_ack")) + b"\n"
    )
    with pytest.raises(ValueError, match="kind"):
        recount_capture(tmp_path, {"source": 2, "collector": 1})


def test_recount_rejects_backward_actual_start_even_when_each_timestamp_is_after_schedule(tmp_path):
    rows = [raw_frame("source", 0, "source"), raw_frame("source", 1, "input_ack")]
    rows[1]["_capture"]["started_ns"] = 150
    (tmp_path / "observations.jsonl").write_bytes(
        b"".join(canonical_json(row) + b"\n" for row in rows)
    )
    with pytest.raises(ValueError, match="clock|order"):
        recount_capture(tmp_path, {"source": 2, "collector": 0})


def test_failed_partial_merge_recounts_complete_preserved_spools_not_truncated_merge(tmp_path):
    def interrupted_merge(source, _collector, destination):
        with source.open("rb") as original, destination.open("xb") as partial:
            partial.write(original.readline())
        raise OSError("controlled partial merge")

    trace = AuditTrace(tmp_path, mode="split")
    with patch("ctr_platform.trace_io.merge_audit_spools", side_effect=interrupted_merge):
        with pytest.raises(RuntimeError, match="incomplete"):
            with trace:
                for role, index, kind in (
                    ("source", 0, "source"),
                    ("source", 1, "input_ack"),
                    ("collector", 0, "result"),
                ):
                    row = raw_frame(role, index, kind)
                    trace.write(role, kind, {k: v for k, v in row.items() if k != "kind"})
    assert not trace.summary()["capture_complete"]
    assert (tmp_path / "observations.jsonl").exists()
    expected = {"source": 2, "collector": 1}
    assert recount_capture(tmp_path, expected)["counts"] == {"source": 1, "collector": 0}
    retained = recount_capture(tmp_path, expected, merged_complete=False)
    assert retained["counts"] == expected and retained["complete_planned"]
    assert retained["input_selection"] == "preserved_role_spools"


def test_foreground_failure_stops_intake_and_keeps_exact_conservation(tmp_path):
    enabled, thresholds = gc.isenabled(), gc.get_threshold()
    original = AuditTrace._persist

    def fail_ack(self, role, kind, encoded):
        if kind == "input_ack":
            raise OSError("controlled disk failure")
        return original(self, role, kind, encoded)

    with patch.object(AuditTrace, "_persist", fail_ack):
        report = run_small(tmp_path, audit_writer_mode="split")
    assert not report["capture_valid"] and not report["service_rate_evidence_valid"]
    assert report["roles"]["source"]["failed"] == 1
    assert report["roles"]["source"]["admitted"] == 1
    for role in report["roles"].values():
        assert role["scheduled"] == role["admitted"] + role["failed"] + role["unsent"]
    assert not (tmp_path / "run/observations.jsonl").exists()
    assert (tmp_path / "run/source-observations.jsonl").exists()
    assert report["errors"]
    assert report["logical"]["partial"] >= 1
    assert gc.isenabled() == enabled and gc.get_threshold() == thresholds
    assert report["source_gc"]["thresholds_at_start"] == thresholds
    assert report["source_gc"]["thresholds_at_finish"] == thresholds


def test_queued_actor_failure_joins_and_retains_unwritten_admission_evidence(tmp_path):
    with patch.object(AuditTrace, "_persist", side_effect=OSError("controlled actor disk failure")):
        report = run_small(tmp_path, audit_writer_mode="queued")
    assert not report["capture_valid"] and not report["service_rate_evidence_valid"]
    queue = report["audit_io"]["queue"]
    assert queue["writer_alive"] is False
    assert queue["accepted_records"] > queue["written_records"]
    assert queue["limits"]["max_pending_records"] == 8192
    assert report["recount"]["counts"] == {"source": 0, "collector": 0}


def test_fatal_join_is_not_downgraded_and_active_streams_are_not_closed(tmp_path, monkeypatch):
    from ctr_platform import capture_benchmark
    from ctr_platform.trace_io import FatalAuditCleanupError

    enabled, instances, exits = gc.isenabled(), [], []
    original_class, original_exit = capture_benchmark._MeasuredTrace, AuditTrace.__exit__

    def capture_instance(*args, **kwargs):
        instance = original_class(*args, **kwargs)
        instances.append(instance)
        return instance

    def record_exit(*args):
        exits.append(True)
        return original_exit(*args)

    monkeypatch.setattr(capture_benchmark, "_MeasuredTrace", capture_instance)
    monkeypatch.setattr(AuditTrace, "__exit__", record_exit)
    with patch.object(
        capture_benchmark,
        "_join_paced",
        side_effect=FatalAuditCleanupError("controlled live thread"),
    ):
        with pytest.raises(FatalAuditCleanupError, match="live thread"):
            run_small(tmp_path)
    assert not exits and gc.isenabled() == enabled
    # The production contract requires process exit. The unit fixture instead
    # releases/stops its tiny threads, then closes only after none can write.
    for thread in threading.enumerate():
        if thread.name in {"capture-source", "capture-collector"}:
            thread.join(timeout=1)
            assert not thread.is_alive()
    instances[0]._close_streams()


@pytest.mark.parametrize("selected", ("source", "collector", "actor"))
def test_profile_is_selected_thread_local_diagnostic_not_service_rate(tmp_path, selected):
    report = run_small(tmp_path, audit_writer_mode="queued", profile=True, profile_role=selected)
    assert report["capture_valid"]
    assert not report["service_rate_evidence_valid"]
    assert report["config"]["profile_role"] == selected
    assert report["config"]["profile_backend"] == "stdlib.profile.Profile"
    assert report["config"]["profile_timer"] == "time.thread_time"
    assert report["config"]["profile_bias"] == 0.0
    for role in ("source", "collector", "actor"):
        path = tmp_path / "run" / f"{role}.pstats"
        assert path.exists() == (role == selected)
    stats = pstats.Stats(str(tmp_path / "run" / f"{selected}.pstats"))
    assert stats.total_calls > 0
    # In queued mode _persist executes only in the actual I/O actor, never in
    # either paced foreground role. This guards profile scope, not just filenames.
    assert any(name[2] == "_persist" for name in stats.stats) == (selected == "actor")
