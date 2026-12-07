"""Matched call evidence, bounded accounting and original-error preservation."""

import itertools
import threading

import pytest

from ctr_platform.capture_attribution import CaptureAttribution
from ctr_platform.trace_io import FatalAuditCleanupError


def attribution(walls, cpus, tid=123):
    wall, cpu = iter(walls), iter(cpus)
    return CaptureAttribution(
        wall_ns=lambda: next(wall), cpu_ns=lambda: next(cpu), native_id=lambda: tid
    )


def test_matched_cpu_can_exceed_wall_without_clamping_or_failed_evidence():
    evidence = attribution([100, 150], [1000, 1100])
    calls = []
    assert evidence.call("source", "input_ack", lambda: calls.append("once") or "value") == "value"
    source = evidence.summary()["roles"]["source"]
    assert calls == ["once"]
    assert source["body_calls"] == source["timed_calls"] == 1
    assert source["wall_total_ns"] == 50 and source["cpu_total_ns"] == 100
    assert source["cpu_exceeds_wall_calls"] == 1
    assert source["native_thread_id"] == 123
    row = source["top_calls"][0]
    assert (row["wall_ns"], row["cpu_ns"], row["kind"]) == (50, 100, "input_ack")
    assert row["started_ns"] == 100 and row["finished_ns"] == 150
    assert row["cpu_started_ns"] == 1000 and row["cpu_finished_ns"] == 1100
    assert evidence.summary()["valid"]


def test_top_eight_and_omissions_use_unique_timed_calls_including_failed_body():
    walls, cpus = [], []
    for duration in range(1, 13):
        walls.extend([100 * duration, 101 * duration])
        cpus.extend([1000 * duration, 1002 * duration])
    evidence = attribution(walls, cpus)
    failure = OSError("controlled failed write")
    for duration in range(1, 13):

        def body(duration=duration):
            if duration == 12:
                raise failure

        if duration == 12:
            with pytest.raises(OSError) as captured:
                evidence.call("collector", "result", body)
            assert captured.value is failure
        else:
            evidence.call("collector", "result", body)
    role = evidence.summary()["roles"]["collector"]
    assert role["attempted_calls"] == role["body_calls"] == role["timed_calls"] == 12
    assert role["failed_calls"] == 1 and role["cpu_exceeds_wall_calls"] == 12
    assert role["wall_total_ns"] == 78 and role["cpu_total_ns"] == 156
    assert role["top_saved"] == 8 and role["top_omitted"] == 4 and role["top_truncated"]
    assert [row["wall_ns"] for row in role["top_calls"]] == list(range(12, 4, -1))
    assert role["top_calls"][0]["body_succeeded"] is False


@pytest.mark.parametrize(
    "walls,cpus",
    [([100, 99], [1000, 1010]), ([100, 110], [1000, 999]), ([100, True], [1000, 1010])],
)
def test_invalid_end_timers_fail_closed_after_one_body_call(walls, cpus):
    evidence, called = attribution(walls, cpus), []
    with pytest.raises(ValueError):
        evidence.call("source", "source", lambda: called.append(True))
    role = evidence.summary()["roles"]["source"]
    assert called == [True] and role["body_calls"] == 1
    assert role["timed_calls"] == 0 and role["timing_errors"] == 1
    assert not evidence.summary()["valid"]


def test_timing_failure_never_masks_the_same_original_base_exception():
    evidence = attribution([100, 90], [1000, 1010])
    primary = FatalAuditCleanupError("original fatal failure")

    def body():
        raise primary

    with pytest.raises(FatalAuditCleanupError) as captured:
        evidence.call("source", "source", body)
    assert captured.value is primary
    assert primary.__notes__
    role = evidence.summary()["roles"]["source"]
    assert role["failed_calls"] == role["timing_errors"] == 1
    assert not evidence.summary()["valid"]


def test_bad_start_timer_prevents_body_and_role_identity_cannot_silently_change():
    evidence, called = attribution([True], []), []
    with pytest.raises(ValueError):
        evidence.call("source", "source", lambda: called.append(True))
    assert not called and evidence.summary()["roles"]["source"]["body_calls"] == 0
    tids = iter([100, 101])
    clocks = itertools.count()
    evidence = CaptureAttribution(
        wall_ns=lambda: next(clocks), cpu_ns=lambda: next(clocks), native_id=lambda: next(tids)
    )
    evidence.call("source", "source", lambda: None)
    with pytest.raises(ValueError, match="thread"):
        evidence.call("source", "source", lambda: called.append(True))
    assert not called and not evidence.summary()["valid"]


def test_concurrent_role_errors_keep_shared_cap_and_exact_omission_count():
    def seed_failure():
        raise ValueError("seeded timing failure")

    evidence = CaptureAttribution(wall_ns=seed_failure, cpu_ns=lambda: 0, native_id=lambda: 123)
    for _ in range(31):
        with pytest.raises(ValueError):
            evidence.call("source", "source", lambda: pytest.fail("body must not run"))
    barrier = threading.Barrier(2)

    class ConcurrentTimerError(ValueError):
        def __str__(self):
            barrier.wait(timeout=2)
            return "concurrent timing failure"

    def concurrent_failure():
        raise ConcurrentTimerError()

    evidence.wall_ns = concurrent_failure
    caught = []

    def fail_role(role):
        try:
            evidence.call(role, "source", lambda: pytest.fail("body must not run"))
        except ConcurrentTimerError:
            caught.append(role)

    threads = [threading.Thread(target=fail_role, args=(role,)) for role in ("source", "collector")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)
    assert all(not thread.is_alive() for thread in threads)
    assert set(caught) == {"source", "collector"}
    result = evidence.summary()
    assert result["error_count"] == 33
    assert len(result["errors"]) == 32 and result["errors_omitted"] == 1
    assert sum(role["timing_errors"] for role in result["roles"].values()) == 33
    assert not result["valid"]
