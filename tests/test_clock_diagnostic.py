"""Exact clock evidence and bounded execution, never real-time performance tests."""

import inspect
import json
import time

import pytest

from ctr_platform.artifacts import canonical_json
from ctr_platform.clock_diagnostic import ClockEvidence, ClockSample, run_clock_diagnostic

BASE = 2**60


def sample(before, after, offset=BASE):
    return ClockSample(before, offset + before + 1, offset + after - 1, after)


def test_overlapping_categories_count_one_sample_without_false_truncation():
    evidence = ClockEvidence(max_events=1)
    evidence.observe(sample(100, 200))
    evidence.observe(sample(300, 400, BASE - 1_000_000))
    result = evidence.summary()
    assert result["negative_epoch_samples"] == 1
    assert result["offset_interval_drop_samples"] == 1
    assert result["negative_monotonic_samples"] == 0
    assert result["anomaly_samples"] == result["events_saved"] == 1
    assert result["events_omitted"] == 0 and not result["events_truncated"]
    encoded = canonical_json(result)
    restored = json.loads(encoded)
    epoch = restored["events"][0]["current"]["epoch_first_ns"]
    assert type(epoch) is int and epoch == BASE - 1_000_000 + 301


def test_saved_cap_uses_union_and_preserves_each_category_count():
    evidence = ClockEvidence(max_events=1)
    for index in range(3):
        evidence.observe(sample(100 + 200 * index, 200 + 200 * index, BASE - index * 1_000_000))
    result = evidence.summary()
    assert result["samples"] == 3
    assert result["negative_epoch_samples"] == result["offset_interval_drop_samples"] == 2
    assert result["anomaly_samples"] == 2
    assert result["events_saved"] == result["events_omitted"] == 1
    assert result["events_truncated"]


def test_preemption_width_does_not_invent_a_clock_offset_drop():
    evidence = ClockEvidence()
    evidence.observe(ClockSample(0, BASE + 1, BASE + 999_999, 1_000_000))
    evidence.observe(ClockSample(2_000_000, BASE + 2_000_010, BASE + 2_000_020, 2_000_100))
    result = evidence.summary()
    assert result["anomaly_samples"] == 0
    assert result["offset_interval_drop_samples"] == 0


def test_reported_coarse_resolution_prevents_quantization_false_offset_drop():
    evidence = ClockEvidence(resolution_padding_ns=15_625_100)
    evidence.observe(ClockSample(1_000_000, BASE, BASE, 1_000_100))
    evidence.observe(ClockSample(3_000_000, BASE, BASE, 3_000_100))
    result = evidence.summary()
    assert result["anomaly_samples"] == result["offset_interval_drop_samples"] == 0


def test_offset_drop_beyond_resolution_is_retained_without_direct_epoch_reversal():
    evidence = ClockEvidence(resolution_padding_ns=15_625_100)
    evidence.observe(ClockSample(0, BASE + 1, BASE + 99, 100))
    evidence.observe(
        ClockSample(1_000_000_000, BASE + 900_000_001, BASE + 900_000_099, 1_000_000_100)
    )
    result = evidence.summary()
    assert result["negative_epoch_samples"] == 0
    assert result["offset_interval_drop_samples"] == result["anomaly_samples"] == 1


def test_resolution_padding_never_hides_a_direct_backward_epoch_reading():
    evidence = ClockEvidence(resolution_padding_ns=1_000_000_000)
    evidence.observe(sample(100, 200))
    evidence.observe(sample(300, 400, BASE - 1_000_000))
    result = evidence.summary()
    assert result["negative_epoch_samples"] == result["anomaly_samples"] == 1
    assert result["offset_interval_drop_samples"] == 0


@pytest.mark.parametrize("invalid", [True, -1, 1.0, 2**63])
def test_resolution_padding_is_a_bounded_nonnegative_integer(invalid):
    with pytest.raises(ValueError):
        ClockEvidence(resolution_padding_ns=invalid)


def test_default_interval_reader_and_resolution_metadata_match_benchmark_clock():
    from ctr_platform import clock_diagnostic

    default = inspect.signature(run_clock_diagnostic).parameters["monotonic_ns"].default
    assert default is time.perf_counter_ns
    runtime = clock_diagnostic._runtime(False)
    assert runtime["interval_clock"] == "perf_counter"
    assert runtime["builtin_clock_info"]["perf_counter"] == vars(
        time.get_clock_info("perf_counter")
    )
    padding = clock_diagnostic._resolution_padding_ns(
        {
            "time": {"resolution": 0.015625},
            "perf_counter": {"resolution": 1e-7},
        }
    )
    assert padding == 15_625_100


def test_intra_and_inter_monotonic_reversal_keep_direct_evidence_without_offset_claim():
    evidence = ClockEvidence(offset_drop_threshold_ns=0)
    evidence.observe(sample(100, 200))
    evidence.observe(sample(150, 170, BASE - 1_000_000))
    evidence.observe(ClockSample(300, BASE + 1, BASE, 250))
    result = evidence.summary()
    assert result["negative_monotonic_samples"] == 2
    assert result["negative_epoch_samples"] == 2
    assert result["anomaly_samples"] == 2
    assert result["offset_interval_drop_samples"] == 0


@pytest.mark.parametrize("invalid", [True, 1.0, "1", -1, 2**63])
def test_clock_readings_are_exact_nonnegative_int64_not_coerced(invalid):
    with pytest.raises(ValueError):
        ClockSample(invalid, BASE, BASE + 1, 100)


@pytest.mark.parametrize(
    "options",
    [
        {"duration_seconds": True},
        {"duration_seconds": float("nan")},
        {"duration_seconds": 0},
        {"duration_seconds": 601},
        {"sample_rate": True},
        {"sample_rate": 0},
        {"sample_rate": 10_001},
        {"max_samples": 0},
        {"max_samples": 1_000_001},
        {"duration_seconds": 1, "sample_rate": 2, "max_samples": 1},
        {"max_events": 0},
        {"max_events": 1025},
        {"offset_drop_threshold_ns": True},
        {"offset_drop_threshold_ns": -1},
    ],
)
def test_invalid_controls_fail_before_sampling_or_output(tmp_path, options):
    target = tmp_path / "invalid.json"

    def forbidden():
        pytest.fail("invalid controls reached clock sampling")

    with pytest.raises(ValueError):
        run_clock_diagnostic(target, epoch_ns=forbidden, monotonic_ns=forbidden, **options)
    assert not target.exists()


class FakeClock:
    def __init__(self):
        self.now = 100
        self.sleeps = []

    def monotonic(self):
        self.now += 10
        return self.now

    def epoch(self):
        self.now += 10
        return BASE + self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += round(seconds * 1e9)


def test_fake_execution_records_numeric_evidence_and_refuses_overwrite_before_clocks(tmp_path):
    target, clocks = tmp_path / "clock.json", FakeClock()
    result = run_clock_diagnostic(
        target,
        duration_seconds=0.004,
        sample_rate=500,
        max_samples=2,
        epoch_ns=clocks.epoch,
        monotonic_ns=clocks.monotonic,
        sleep=clocks.sleep,
    )
    assert result["completed"] and result["status"] == "no_anomalies_observed"
    assert result["samples"] == 2 and result["anomaly_samples"] == 0
    assert result["clock_stability_certified"] is False
    assert result["runtime"]["injected_clock_readers"]
    assert json.loads(target.read_bytes())["last_sample"]["epoch_first_ns"] > 2**53
    assert all(0 < delay <= 1 / 500 for delay in clocks.sleeps)
    original = target.read_bytes()

    def forbidden():
        pytest.fail("existing output reached clock sampling")

    with pytest.raises(FileExistsError):
        run_clock_diagnostic(target, epoch_ns=forbidden, monotonic_ns=forbidden)
    assert target.read_bytes() == original


def test_stalled_monotonic_has_finite_iterations_and_cannot_report_completed(tmp_path):
    sleeps = []
    result = run_clock_diagnostic(
        tmp_path / "stalled.json",
        duration_seconds=0.004,
        sample_rate=500,
        max_samples=2,
        monotonic_ns=lambda: 0,
        epoch_ns=lambda: BASE,
        sleep=sleeps.append,
    )
    assert result["samples"] == 2 and len(sleeps) <= 2
    assert not result["completed"] and result["status"] == "incomplete"
    assert result["clock_stability_certified"] is False
    assert all(0 < delay <= 1 / 500 for delay in sleeps)


def test_invalid_reader_is_failed_evidence_not_healthy_result(tmp_path):
    clocks = FakeClock()
    result = run_clock_diagnostic(
        tmp_path / "invalid-reader.json",
        duration_seconds=0.004,
        sample_rate=500,
        max_samples=2,
        epoch_ns=lambda: True,
        monotonic_ns=clocks.monotonic,
        sleep=clocks.sleep,
    )
    assert not result["completed"] and result["status"] == "failed"
    assert result["error"]["type"] == "ValueError"
    assert result["samples"] == 0


def test_direct_reversal_remains_anomalous_when_sampling_duration_is_incomplete(tmp_path):
    readings = iter((BASE + 2, BASE + 1, BASE + 2, BASE + 1))
    result = run_clock_diagnostic(
        tmp_path / "incomplete-reversal.json",
        duration_seconds=0.004,
        sample_rate=500,
        max_samples=2,
        epoch_ns=lambda: next(readings),
        monotonic_ns=lambda: 0,
        sleep=lambda _seconds: None,
    )
    assert not result["completed"]
    assert result["status"] == "anomalies_observed"
    assert result["negative_epoch_samples"] == result["anomaly_samples"] == 2
    assert result["clock_stability_certified"] is False
