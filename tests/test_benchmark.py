"""Exact measurement rules, independent of broker or timing performance."""

import gc
import json
import queue
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import MagicMock, patch

from ctr_platform.accounting import Deadline, ScoreIdentity
from ctr_platform.benchmark import (
    CollectedResult,
    SourceEvent,
    run_benchmark,
    summarize,
    validate_limits,
    validate_source_poll_tail_ns,
)
from ctr_platform.model import load_bundle
from ctr_platform.training import TrainingConfig, train
from ctr_platform.wire import ScoreResult, SourcePosition, decode_job, encode_result
from tests.support import fixture_splits


class BenchmarkTests(unittest.TestCase):
    def event(self, event_id="event", *, phase="measure", sent_ns=1_100, acked_ns=1_110):
        return SourceEvent(
            event_id=event_id,
            source_id="source-row",
            phase=phase,
            scheduled_ns=1_100,
            sent_ns=sent_ns,
            emitted_at_ns=10_000 if sent_ns is not None else None,
            acked_ns=acked_ns,
        )

    def result(
        self,
        event_id="event",
        *,
        at_ns=1_150,
        status="scored",
        probability=0.2,
        run_id="run",
        bundle_id="bundle",
        deadline=None,
    ):
        return CollectedResult(
            result=ScoreResult(
                identity=ScoreIdentity(run_id, event_id, bundle_id),
                deadline=deadline or Deadline(10_000, 100),
                status=status,
                source=SourcePosition("requests", 0, 0),
                received_at_ns=10_001,
                completed_at_ns=10_110 if status == "expired" else 10_010,
                probability=probability if status == "scored" else None,
                reason="deadline" if status != "scored" else None,
                scoring_ns=1,
                batch_size=1,
            ),
            observed_monotonic_ns=at_ns,
            observed_epoch_ns=10_000 + at_ns - 1_100,
        )

    def summary(self, events, results):
        return summarize(
            events,
            results,
            run_id="run",
            bundle_id="bundle",
            measure_start_ns=1_000,
            measure_end_ns=2_000,
            ttl_ns=100,
        )

    def test_deadline_inclusive_and_late_scores_still_complete(self):
        for at_ns, timely in ((1_200, 1), (1_201, 0)):
            with self.subTest(at_ns=at_ns):
                report = self.summary([self.event()], [self.result(at_ns=at_ns)])
                self.assertEqual(report["counts"]["completed"], 1)
                self.assertEqual(report["counts"]["timely"], timely)
                self.assertEqual(report["counts"]["goodput_completions"], timely)

    def test_duplicates_expiry_and_iteration_order(self):
        scored = self.result()
        expiry = self.result(at_ns=1_250, status="expired")
        first = self.summary([self.event()], [scored, scored, expiry])
        second = self.summary([self.event()], [expiry, scored, scored])
        self.assertEqual(first, second)
        self.assertEqual(first["counts"]["completed"], 1)
        self.assertEqual(first["counts"]["duplicate_scores"], 1)
        self.assertEqual(first["counts"]["mixed_outcomes"], 1)

    def test_warmup_and_drain_do_not_inflate_window_goodput(self):
        warmup = self.event("warm", phase="warmup")
        measured = self.event(sent_ns=1_950)
        results = [self.result("warm"), self.result(at_ns=2_000)]
        report = self.summary([warmup, measured], results)
        self.assertEqual(report["counts"]["scheduled"], 1)
        self.assertEqual(report["counts"]["timely"], 1)
        self.assertEqual(report["counts"]["goodput_completions"], 0)

    def test_missing_and_unknown_ack_ids_are_explicit(self):
        acknowledged = self.event("missing")
        unknown = self.event("unacked", acked_ns=None)
        report = self.summary([acknowledged, unknown], [])
        self.assertEqual(report["missing_acknowledged_ids"], ["missing"])
        self.assertEqual(report["unknown_ack_ids"], ["unacked"])
        self.assertIsNone(report["latency_ms"]["p99"])
        self.assertEqual(report["service_deadline_success"], 0)

    def test_generator_misses_remain_in_workload_denominator(self):
        events = [self.event(), self.event("unsent", sent_ns=None, acked_ns=None)]
        report = self.summary(events, [self.result()])
        self.assertEqual(report["counts"]["sent"], 1)
        self.assertEqual(report["counts"]["unsent"], 1)
        self.assertEqual(report["service_deadline_success"], 1)
        self.assertEqual(report["workload_fulfillment"], 0.5)
        self.assertTrue(report["delivery_accounting_valid"])
        self.assertFalse(report["arrival_fidelity"]["valid"])
        self.assertFalse(report["claim_valid"])

    def test_unknown_identity_bundle_deadline_and_conflicting_probability_fail_claim(self):
        invalid_cases = (
            [self.result("unknown")],
            [self.result(bundle_id="other")],
            [self.result(deadline=Deadline(10_001, 100))],
            [self.result(probability=0.2), self.result(probability=0.3)],
        )
        for results in invalid_cases:
            with self.subTest(results=results):
                report = self.summary([self.event()], results)
                self.assertFalse(report["claim_valid"])
                self.assertTrue(report["audit_errors"])

    def test_foreign_run_is_excluded_and_reported(self):
        report = self.summary([self.event()], [self.result(), self.result(run_id="foreign")])
        self.assertEqual(report["counts"]["completed"], 1)
        self.assertEqual(report["counts"]["foreign_results"], 1)

    def test_unknown_arrival_rate_does_not_turn_a_clean_delivery_audit_into_capacity_evidence(self):
        report = self.summary([self.event()], [self.result()])
        self.assertTrue(report["delivery_accounting_valid"])
        self.assertFalse(report["arrival_fidelity"]["valid"])
        self.assertFalse(report["claim_valid"])

    def test_arrival_fidelity_is_separate_from_correct_timely_prediction_accounting(self):
        for delay, expected in ((0, True), (20_000_000, False)):
            with self.subTest(delay=delay):
                events, results = [], []
                for index in range(10):
                    scheduled = index * 100_000_000
                    sent = scheduled + delay
                    emitted = 100_000_000_000 + sent
                    identity = ScoreIdentity("run", str(index), "bundle")
                    deadline = Deadline(emitted, 250_000_000)
                    events.append(
                        SourceEvent(
                            str(index),
                            "row",
                            "measure",
                            scheduled,
                            sent_ns=sent,
                            emitted_at_ns=emitted,
                            acked_ns=sent + 1,
                        )
                    )
                    results.append(
                        CollectedResult(
                            ScoreResult(
                                identity,
                                deadline,
                                "scored",
                                SourcePosition("requests", 0, index),
                                emitted + 1,
                                emitted + 10,
                                probability=0.2,
                            ),
                            sent + 1000,
                            emitted + 1000,
                        )
                    )
                report = summarize(
                    events,
                    results,
                    run_id="run",
                    bundle_id="bundle",
                    measure_start_ns=0,
                    measure_end_ns=1_000_000_000,
                    ttl_ns=250_000_000,
                    expected_rate=10,
                )
                self.assertTrue(report["delivery_accounting_valid"])
                self.assertEqual(report["service_deadline_success"], 1)
                self.assertEqual(report["arrival_fidelity"]["valid"], expected)
                self.assertEqual(report["claim_valid"], expected)

    def test_nearest_rank_latency_and_schedule_lateness(self):
        events = [self.event(str(i)) for i in range(3)]
        results = [self.result(str(i), at_ns=1_100 + delay) for i, delay in enumerate((10, 20, 90))]
        report = self.summary(events, results)
        self.assertAlmostEqual(report["latency_ms"]["p50"], 0.00002)
        self.assertAlmostEqual(report["latency_ms"]["p99"], 0.00009)
        self.assertEqual(report["scheduling_lateness_ms"]["p99"], 0)

    def test_intended_count_bounds_and_invalid_durations_fail_before_running(self):
        valid = {
            "rate": 2,
            "warmup_seconds": 1,
            "measure_seconds": 1,
            "drain_seconds": 1,
            "ttl_ms": 1,
            "max_records": 4,
        }
        self.assertEqual(validate_limits(**valid), (2, 2))
        for field, invalid in (
            ("rate", True),
            ("rate", 0),
            ("measure_seconds", 0),
            ("warmup_seconds", -1),
            ("drain_seconds", float("inf")),
            ("ttl_ms", float("nan")),
            ("max_records", 3),
            ("max_records", 2_000_001),
        ):
            with self.subTest(field=field, invalid=invalid), self.assertRaises(ValueError):
                validate_limits(**(valid | {field: invalid}))

    def test_result_telemetry_is_record_weighted_and_ignores_duplicate_delivery(self):
        first = self.result("first")
        first = replace(first, result=replace(first.result, scoring_ns=8, batch_size=1))
        second = self.result("second")
        second = replace(second, result=replace(second.result, scoring_ns=8, batch_size=4))
        warm = self.result("warm")
        warm = replace(warm, result=replace(warm.result, scoring_ns=8, batch_size=64))
        events = [self.event("first"), self.event("second"), self.event("warm", phase="warmup")]
        report = self.summary(events, [first, first, first, second, warm])
        telemetry = report["measured_result_telemetry"]
        self.assertEqual(
            telemetry["realized_batch_size"],
            {
                "unit": "records",
                "count": 2,
                "mean": 2.5,
                "p50": 1,
                "p95": 4,
                "min": 1,
                "max": 4,
            },
        )
        self.assertEqual(
            telemetry["combined_transform_inference_ns_per_prediction"],
            {
                "unit": "ns/prediction",
                "count": 2,
                "mean": 5,
                "p50": 2,
                "p95": 8,
                "min": 2,
                "max": 8,
            },
        )
        self.assertEqual(report["counts"]["duplicate_scores"], 2)
        self.assertIn("record", telemetry["weighting"])
        self.assertIn("not", telemetry["weighting"])

    def test_source_gc_diagnostics_capture_pauses_without_changing_gc_policy(self):
        from ctr_platform.benchmark import GCPauseTrace

        original_callbacks = list(gc.callbacks)
        originally_enabled = gc.isenabled()
        with GCPauseTrace(max_events=1) as tracing:
            garbage = []
            garbage.append(garbage)
            del garbage
            gc.collect()
            gc.collect()
        self.assertEqual(gc.callbacks, original_callbacks)
        self.assertEqual(gc.isenabled(), originally_enabled)
        self.assertEqual(len(tracing.intervals), 1)
        self.assertGreaterEqual(tracing.summary()["collection_count"], 2)
        self.assertGreaterEqual(tracing.summary()["dropped_intervals"], 1)
        self.assertGreaterEqual(tracing.intervals[0]["duration_ns"], 0)
        self.assertGreaterEqual(
            tracing.summary()["total_pause_ns"], tracing.summary()["max_pause_ns"]
        )
        with self.assertRaisesRegex(RuntimeError, "expected test failure"):
            with GCPauseTrace():
                raise RuntimeError("expected test failure")
        self.assertEqual(gc.callbacks, original_callbacks)

    def test_submillisecond_pacing_uses_positive_sleep_and_nonblocking_callbacks(self):
        from ctr_platform.benchmark import _wait_until

        class Clock:
            now = 0

            def __init__(self):
                self.sleeps = []
                self.polls = []

            def read(self):
                return self.now

            def sleep(self, seconds):
                self.sleeps.append(seconds)
                self.now += round(seconds * 1e9)

            def poll(self, timeout):
                self.polls.append(timeout)

        clock = Clock()
        reached = _wait_until(400_000, Event(), clock, clock=clock.read, sleep=clock.sleep)
        self.assertTrue(reached)
        self.assertEqual(clock.sleeps, [0.0004])
        self.assertEqual(clock.polls, [0])
        self.assertGreaterEqual(clock.now, 400_000)

    def test_pacing_stop_and_oversleep_do_not_reset_absolute_arrival(self):
        from ctr_platform.benchmark import _wait_until

        stop = Event()
        stop.set()

        class Producer:
            def poll(self, _timeout):
                raise AssertionError("stopped pacing must not service callbacks")

        self.assertFalse(
            _wait_until(
                400_000,
                stop,
                Producer(),
                clock=lambda: 0,
                sleep=lambda _seconds: self.fail("stopped pacing slept"),
            )
        )
        stop.clear()
        stamps = [0]
        polls = []

        class ActiveProducer:
            def poll(self, timeout):
                polls.append(timeout)

        def oversleep(seconds):
            stamps[0] += round(seconds * 1e9) + 1_000_000

        self.assertTrue(
            _wait_until(400_000, stop, ActiveProducer(), clock=lambda: stamps[0], sleep=oversleep)
        )
        # The unchanged caller phase-end gate rejects this late arrival.
        self.assertGreaterEqual(stamps[0], 1_000_000)
        self.assertEqual(polls, [0])

    def test_pacer_without_producer_rechecks_absolute_target_after_early_sleep(self):
        from ctr_platform.benchmark import _wait_until

        now, sleeps = [0], []
        target = 25_000_000

        def early_once(seconds):
            sleeps.append(seconds)
            requested = round(seconds * 1e9)
            now[0] += requested // 2 if len(sleeps) == 1 else requested

        self.assertTrue(_wait_until(target, Event(), clock=lambda: now[0], sleep=early_once))
        self.assertGreaterEqual(now[0], target)
        self.assertGreater(len(sleeps), 1)
        self.assertTrue(all(0 < seconds <= 0.01 for seconds in sleeps))

    def test_pacer_without_producer_cancels_between_bounded_sleeps(self):
        from ctr_platform.benchmark import _wait_until

        stop, now, sleeps = Event(), [0], []

        def cancel(seconds):
            sleeps.append(seconds)
            now[0] += round(seconds * 1e9)
            stop.set()

        self.assertFalse(_wait_until(1_000_000_000, stop, clock=lambda: now[0], sleep=cancel))
        self.assertEqual(len(sleeps), 1)
        self.assertLessEqual(now[0], 10_000_000)

    def test_producer_poll_crossing_target_does_not_add_a_sleep(self):
        from ctr_platform.benchmark import _wait_until

        now, polls = [0], []

        class Producer:
            def poll(self, timeout):
                polls.append(timeout)
                now[0] += 2_000_000

        self.assertTrue(
            _wait_until(
                1_000_000,
                Event(),
                Producer(),
                clock=lambda: now[0],
                sleep=lambda _seconds: self.fail("target already reached"),
            )
        )
        self.assertEqual(polls, [0])

    def test_source_poll_tail_bounds_are_strict_integers(self):
        for value in (0, 500_000, 1_000_000):
            self.assertEqual(validate_source_poll_tail_ns(value), value)
        for value in (True, False, None, "500000", 0.0, 500_000.0, -1, 1_000_001):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_source_poll_tail_ns(value)

    def test_zero_poll_tail_preserves_legacy_clock_poll_sleep_order(self):
        from ctr_platform.benchmark import _wait_until

        now, calls = [0], []

        def clock():
            calls.append(("clock", now[0]))
            return now[0]

        def sleep(seconds):
            calls.append(("sleep", seconds))
            now[0] += round(seconds * 1e9)

        class Producer:
            def poll(self, timeout):
                calls.append(("poll", timeout))

        self.assertTrue(
            _wait_until(400_000, Event(), Producer(), clock=clock, sleep=sleep, poll_tail_ns=0)
        )
        self.assertEqual(
            calls,
            [("clock", 0), ("poll", 0), ("clock", 0), ("sleep", 0.0004), ("clock", 400_000)],
        )

    def test_native_poll_tail_sleeps_only_before_tail_and_never_returns_early(self):
        from ctr_platform.benchmark import _wait_until

        class ClockProducer:
            def __init__(self):
                self.now, self.sleeps, self.polls = 0, [], []

            def clock(self):
                return self.now

            def poll(self, timeout):
                self.polls.append(timeout)
                self.now += 100_000

            def sleep(self, seconds):
                self.sleeps.append(seconds)
                self.now += round(seconds * 1e9)

        for target, expected_sleeps in ((1_000_000, [0.0004]), (400_000, [])):
            with self.subTest(target=target):
                timer = ClockProducer()
                self.assertTrue(
                    _wait_until(
                        target,
                        Event(),
                        timer,
                        clock=timer.clock,
                        sleep=timer.sleep,
                        poll_tail_ns=500_000,
                    )
                )
                self.assertEqual(timer.sleeps, expected_sleeps)
                self.assertTrue(timer.polls and all(timeout == 0 for timeout in timer.polls))
                self.assertEqual(timer.now, target)

    def test_tail_callback_overrun_adds_no_wait_and_cancellation_wins(self):
        from ctr_platform.benchmark import _wait_until

        class ClockProducer:
            def __init__(self, cancel):
                self.now, self.polls, self.stop, self.cancel = 0, [], Event(), cancel

            def clock(self):
                return self.now

            def poll(self, timeout):
                self.polls.append(timeout)
                self.now += 2_000_000
                if self.cancel:
                    self.stop.set()

        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                timer = ClockProducer(cancel)
                reached = _wait_until(
                    1_000_000,
                    timer.stop,
                    timer,
                    clock=timer.clock,
                    sleep=lambda _seconds: self.fail("callback overrun added a sleep"),
                    poll_tail_ns=500_000,
                )
                self.assertEqual(reached, not cancel)
                self.assertEqual(timer.polls, [0])

    def test_tail_oversleep_keeps_original_absolute_target(self):
        from ctr_platform.benchmark import _wait_until

        now, sleeps, polls = [0], [], []

        class Producer:
            def poll(self, timeout):
                polls.append(timeout)
                now[0] += 100_000

        def oversleep(seconds):
            sleeps.append(seconds)
            now[0] += round(seconds * 1e9) + 1_000_000

        self.assertTrue(
            _wait_until(
                2_000_000,
                Event(),
                Producer(),
                clock=lambda: now[0],
                sleep=oversleep,
                poll_tail_ns=500_000,
            )
        )
        self.assertEqual(sleeps, [0.0014])
        self.assertEqual(polls, [0])
        self.assertEqual(now[0], 2_500_000)

    def test_positive_tail_requires_producer_even_if_target_is_already_due(self):
        from ctr_platform.benchmark import _wait_until

        with self.assertRaisesRegex(ValueError, "producer"):
            _wait_until(
                0,
                Event(),
                clock=lambda: self.fail("invalid tail sampled the clock"),
                sleep=lambda _seconds: self.fail("invalid tail slept"),
                poll_tail_ns=500_000,
            )

    def test_bounded_source_gc_policy_restores_enabled_disabled_and_exception_states(self):
        from ctr_platform.benchmark import GCPauseTrace

        original_state = gc.isenabled()
        original_callbacks = list(gc.callbacks)
        try:
            for previously_enabled in (True, False):
                if previously_enabled:
                    gc.enable()
                else:
                    gc.disable()
                with self.subTest(previously_enabled=previously_enabled):
                    with patch("ctr_platform.benchmark.gc.collect") as explicit_collection:
                        with GCPauseTrace(suspend_cyclic_gc=True) as tracing:
                            self.assertFalse(gc.isenabled())
                        self.assertEqual(gc.isenabled(), previously_enabled)
                        self.assertEqual(tracing.summary()["enabled_at_start"], previously_enabled)
                        self.assertFalse(tracing.summary()["enabled_during"])
                        self.assertEqual(tracing.summary()["enabled_at_finish"], previously_enabled)
                        self.assertEqual(
                            tracing.summary()["policy"], "suspend_cyclic_gc_in_bounded_source_audit"
                        )
                        with self.assertRaisesRegex(RuntimeError, "policy test failure"):
                            with GCPauseTrace(suspend_cyclic_gc=True):
                                self.assertFalse(gc.isenabled())
                                raise RuntimeError("policy test failure")
                        self.assertEqual(gc.isenabled(), previously_enabled)
                        explicit_collection.assert_not_called()
                    self.assertEqual(gc.callbacks, original_callbacks)
        finally:
            if original_state:
                gc.enable()
            else:
                gc.disable()


class _LifecycleBackend:
    """Transport lifecycle double with handshakes; never performance evidence."""

    def __init__(self, bundle, mode="valid"):
        self.bundle, self.mode = bundle, mode
        self.now = 1_000_000_000
        self.messages = queue.Queue()
        self.processed, self.closed = Event(), Event()
        self.producer_closed = Event()
        self.inputs, self.callbacks = [], []
        self.first_poll, self.delivered = True, False

    def monotonic_ns(self):
        return self.now

    def epoch_ns(self):
        return 10_000_000_000 + self.now

    def pace(self, scheduled, stop, _producer):
        self.now = max(self.now, scheduled)
        return not stop.is_set()

    class Message:
        def __init__(self, payload=None, failure=None):
            self.payload, self.failure = payload, failure

        def value(self):
            return self.payload

        def error(self):
            return self.failure

        def topic(self):
            return "requests"

        def partition(self):
            return 0

        def offset(self):
            return 0

    def subscribe(self, _topics):
        pass

    def assignment(self):
        return [SourcePosition("results", 0, 0)]

    def consume_poll(self, _timeout):
        if self.mode == "startup_failure":
            raise RuntimeError("controlled startup failure")
        if self.first_poll:
            self.first_poll = False
            return None
        if self.delivered:
            self.processed.set()
            self.delivered = False
        try:
            message = self.messages.get(timeout=0.05)
        except queue.Empty:
            return None
        self.delivered = True
        if self.mode == "result_after_drain":
            self.now = 2_300_000_000
        return message

    def close(self):
        self.closed.set()
        self.processed.set()
        if self.mode == "close_failure":
            raise RuntimeError("controlled collector close failure")

    def produce(self, _topic, *, key, value, on_delivery):
        if self.mode == "buffer_full":
            raise BufferError("controlled queue rejection")
        if self.mode == "produce_failure":
            raise RuntimeError("controlled producer failure")
        job = decode_job(value, expected_bundle_id=self.bundle.bundle_id)
        self.inputs.append(job)
        self.callbacks.append(on_delivery)
        self.processed.clear()
        if self.mode == "malformed_result":
            message = self.Message(b"{not-json}")
        elif self.mode == "consumer_failure":
            message = self.Message(failure="controlled collector transport failure")
        else:
            result = ScoreResult(
                identity=job.identity,
                deadline=job.deadline,
                status="scored",
                source=SourcePosition("requests", 0, 0),
                received_at_ns=job.deadline.emitted_at_ns,
                completed_at_ns=job.deadline.emitted_at_ns,
                probability=float(self.bundle.predict([job.features])[0]),
            )
            message = self.Message(encode_result(result))
        self.messages.put(message)
        if not self.processed.wait(timeout=2):
            raise RuntimeError("test watchdog: collector did not process the controlled message")

    def producer_poll(self, timeout):
        if timeout > 0:
            self.now += max(1, round(timeout * 1e9))
        if self.mode == "ack_on_close":
            return
        self.deliver_callbacks()

    def deliver_callbacks(self):
        callbacks, self.callbacks = self.callbacks, []
        for callback in callbacks:
            callback(
                "controlled delivery ambiguity" if self.mode == "ack_error" else None,
                self.Message(),
            )

    def close_producer(self):
        self.producer_closed.set()
        if self.mode == "ack_on_close":
            for callback in self.callbacks:
                callback("delivery failed during teardown", self.Message())
            self.callbacks = []
        self.deliver_callbacks()
        if self.mode == "producer_close_failure":
            raise RuntimeError("controlled producer close failure")
        return True


class BenchmarkHarnessTests(unittest.TestCase):
    """Real artifact loading plus fake Kafka verifies failure semantics only."""

    @classmethod
    def setUpClass(cls):
        cls.model_temporary = TemporaryDirectory()
        cls.bundle_path = Path(cls.model_temporary.name) / "bundle"
        train(
            fixture_splits(records_per_split=20),
            {"source": "synthetic lifecycle fixture"},
            cls.bundle_path,
            TrainingConfig(n_features=128, max_rounds=3, early_stopping_rounds=1),
        )
        cls.bundle = load_bundle(cls.bundle_path)

    @classmethod
    def tearDownClass(cls):
        cls.model_temporary.cleanup()

    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "source.jsonl"
        self.row = {
            "event_id": "source-1",
            "event_time": "2020-01-01T00:00:00Z",
            "label": 1,
            "features": {"site": "news", "count": 1},
        }
        self.data.write_text(json.dumps(self.row) + "\n", encoding="utf-8")

    def run_controlled(
        self,
        backend,
        *,
        name="measurement",
        encode_failure=False,
        audit_writer_mode="shared",
        source_encoding_mode="per_record",
        source_poll_tail_ns=0,
        on_capture_closed=None,
    ):
        # The fake clock controls scheduling. Thread Events/Queue establish
        # completion order; watchdog timeouts detect deadlocks, not performance.
        from types import SimpleNamespace

        consumer = SimpleNamespace(
            subscribe=backend.subscribe,
            poll=backend.consume_poll,
            assignment=backend.assignment,
            close=backend.close,
        )
        producer = SimpleNamespace(
            produce=backend.produce,
            poll=backend.producer_poll,
            close=backend.close_producer,
        )
        with ExitStack() as stack:
            stack.enter_context(patch("confluent_kafka.Consumer", return_value=consumer))
            backend.producer_factory = stack.enter_context(
                patch("confluent_kafka.Producer", return_value=producer)
            )
            stack.enter_context(
                patch(
                    "ctr_platform.benchmark.time.perf_counter_ns", side_effect=backend.monotonic_ns
                )
            )
            stack.enter_context(
                patch("ctr_platform.benchmark.time.time_ns", side_effect=backend.epoch_ns)
            )
            stack.enter_context(
                patch("ctr_platform.benchmark._wait_until", side_effect=backend.pace)
            )
            if encode_failure:
                stack.enter_context(
                    patch(
                        "ctr_platform.benchmark.encode_job",
                        side_effect=ValueError("controlled encoding failure"),
                    )
                )
            if backend.mode == "startup_failure":
                original_event = Event
                count = [0]

                class FailedStartupReady(original_event):
                    def wait(self, timeout=None):
                        if not backend.closed.wait(timeout=2):
                            raise AssertionError(
                                "test watchdog: failed startup did not close consumer"
                            )
                        return False

                def event_factory():
                    count[0] += 1
                    return FailedStartupReady() if count[0] == 1 else original_event()

                stack.enter_context(
                    patch("ctr_platform.benchmark.threading.Event", side_effect=event_factory)
                )
            return run_benchmark(
                self.data,
                self.bundle_path,
                "fake:9092",
                "requests",
                "results",
                self.root / name,
                rate=1,
                warmup_seconds=0,
                measure_seconds=1,
                drain_seconds=0.1,
                audit_writer_mode=audit_writer_mode,
                source_encoding_mode=source_encoding_mode,
                source_poll_tail_ns=source_poll_tail_ns,
                **({"on_capture_closed": on_capture_closed} if on_capture_closed else {}),
            )

    def test_prepared_replay_preserves_original_deadlines_and_accounting(self):
        legacy_backend, prepared_backend = (
            _LifecycleBackend(self.bundle),
            _LifecycleBackend(self.bundle),
        )
        legacy = self.run_controlled(legacy_backend, name="legacy")
        prepared = self.run_controlled(
            prepared_backend, name="prepared", source_encoding_mode="prepared"
        )
        for field in (
            "counts",
            "latency_ms",
            "rates_per_second",
            "arrival_fidelity",
            "claim_valid",
        ):
            self.assertEqual(legacy[field], prepared[field])
        self.assertEqual(legacy_backend.inputs[0].deadline, prepared_backend.inputs[0].deadline)
        self.assertEqual(
            dict(legacy_backend.inputs[0].features), dict(prepared_backend.inputs[0].features)
        )
        self.assertEqual("prepared", prepared["config"]["source_encoding_mode"])
        self.assertEqual(1, prepared["source_encoding"]["prepared_rows"])
        self.assertGreater(prepared["source_encoding"]["cache_bytes"], 0)
        self.assertEqual(0, legacy["source_encoding"]["cache_bytes"])

    def test_prepared_cache_budget_fails_before_creating_a_producer(self):
        backend = _LifecycleBackend(self.bundle)
        with patch("ctr_platform.benchmark.MAX_PREPARED_CACHE_BYTES", 1, create=True):
            with self.assertRaisesRegex(ValueError, "cache.*budget"):
                self.run_controlled(backend, source_encoding_mode="prepared")
        backend.producer_factory.assert_not_called()
        self.assertEqual([], backend.inputs)

    def test_prepared_cache_includes_every_corpus_row_and_accepts_exact_budget(self):
        from ctr_platform.wire import PreparedJobFeatures

        second = {**self.row, "event_id": "source-2"}
        self.data.write_text(
            json.dumps(self.row) + "\n" + json.dumps(second) + "\n", encoding="utf-8"
        )
        expected_bytes = 2 * PreparedJobFeatures(self.row["features"]).size_bytes
        with patch("ctr_platform.benchmark.MAX_PREPARED_CACHE_BYTES", expected_bytes):
            report = self.run_controlled(
                _LifecycleBackend(self.bundle), source_encoding_mode="prepared"
            )
        self.assertEqual(2, report["source_encoding"]["prepared_rows"])
        self.assertEqual(expected_bytes, report["source_encoding"]["cache_bytes"])

    def test_invalid_encoding_mode_is_not_a_silent_fallback(self):
        for value in ("unknown", True, None):
            with (
                self.subTest(mode=value),
                self.assertRaisesRegex(ValueError, "source_encoding_mode"),
            ):
                self.run_controlled(_LifecycleBackend(self.bundle), source_encoding_mode=value)

    def test_invalid_source_poll_tail_fails_before_transport_or_output(self):
        for value in (True, False, None, "500000", 500_000.0, -1, 1_000_001):
            with self.subTest(value=value):
                backend = _LifecycleBackend(self.bundle)
                with self.assertRaisesRegex(ValueError, "source_poll_tail_ns"):
                    self.run_controlled(backend, source_poll_tail_ns=value)
                backend.producer_factory.assert_not_called()
                self.assertFalse((self.root / "measurement").exists())

    def test_poll_tail_optin_propagates_without_resetting_deadlines_or_accounting(self):
        legacy_backend = _LifecycleBackend(self.bundle)
        legacy = self.run_controlled(legacy_backend, name="legacy")
        backend = _LifecycleBackend(self.bundle)
        original_pace = backend.pace

        def accept_tail(scheduled, stop, producer, *, poll_tail_ns):
            self.assertEqual(poll_tail_ns, 500_000)
            return original_pace(scheduled, stop, producer)

        backend.pace = MagicMock(side_effect=accept_tail)
        report = self.run_controlled(backend, name="tail", source_poll_tail_ns=500_000)
        self.assertEqual(report["config"]["source_poll_tail_ns"], 500_000)
        self.assertEqual(legacy["config"]["source_poll_tail_ns"], 0)
        self.assertEqual(backend.inputs[0].deadline, legacy_backend.inputs[0].deadline)
        for field in ("counts", "arrival_fidelity", "claim_valid"):
            self.assertEqual(report[field], legacy[field])
        self.assertEqual(backend.pace.call_count, 1)
        self.assertEqual(backend.pace.call_args.kwargs, {"poll_tail_ns": 500_000})

    def test_real_bundle_and_controlled_transport_reconcile_without_sending_labels(self):
        backend = _LifecycleBackend(self.bundle)
        report = self.run_controlled(backend)
        self.assertTrue(report["claim_valid"])
        self.assertEqual(report["counts"]["completed"], 1)
        self.assertEqual(report["missing_acknowledged_ids"], [])
        self.assertTrue(backend.closed.is_set())
        self.assertNotIn("label", backend.inputs[0].features)
        self.assertTrue(
            (
                self.root / "measurement" / "source_snapshot" / "ctr_platform" / "benchmark.py"
            ).is_file()
        )

    def test_collector_assignment_is_not_queried_again_after_readiness_latches(self):
        backend = _LifecycleBackend(self.bundle)
        backend.assignment = MagicMock(wraps=backend.assignment)
        report = self.run_controlled(backend)
        self.assertTrue(report["claim_valid"])
        self.assertEqual(report["counts"]["sent"], 1)
        self.assertEqual(report["counts"]["completed"], 1)
        self.assertTrue(backend.closed.is_set())
        backend.assignment.assert_called_once_with()

    def test_collector_waits_for_nonempty_assignment_then_stops_querying(self):
        backend = _LifecycleBackend(self.bundle)
        nonempty_observed = Event()
        assigned = backend.assignment()
        answers = iter(([], [], assigned))

        def assignment_state():
            answer = next(answers, assigned)
            if answer:
                nonempty_observed.set()
            return answer

        backend.assignment = MagicMock(side_effect=assignment_state)
        original_produce = backend.produce

        def produce_only_after_assignment(*args, **kwargs):
            self.assertTrue(nonempty_observed.is_set(), "source started before assignment")
            return original_produce(*args, **kwargs)

        backend.produce = produce_only_after_assignment
        report = self.run_controlled(backend)
        self.assertTrue(report["claim_valid"])
        self.assertEqual(report["counts"]["completed"], 1)
        self.assertTrue(backend.closed.is_set())
        self.assertEqual(backend.assignment.call_count, 3)

    def test_split_audit_capture_preserves_controlled_source_and_result_accounting(self):
        shared = self.run_controlled(
            _LifecycleBackend(self.bundle), name="shared", audit_writer_mode="shared"
        )
        split = self.run_controlled(
            _LifecycleBackend(self.bundle), name="split", audit_writer_mode="split"
        )
        for field in (
            "counts",
            "latency_ms",
            "rates_per_second",
            "delivery_accounting_valid",
            "arrival_fidelity",
        ):
            self.assertEqual(shared[field], split[field])
        self.assertTrue(split["audit_io"]["capture_complete"])
        self.assertEqual(split["audit_io"]["mode"], "split")
        self.assertTrue((self.root / "split" / "observations.jsonl").exists())

    def test_audit_startup_failure_closes_unstarted_kafka_consumer_without_publishing(self):
        backend = _LifecycleBackend(self.bundle)
        with patch(
            "ctr_platform.benchmark.AuditTrace.__enter__",
            side_effect=OSError("controlled audit startup failure"),
        ):
            with self.assertRaisesRegex(OSError, "audit startup failure"):
                self.run_controlled(backend)
        self.assertTrue(backend.closed.is_set())
        self.assertEqual(backend.inputs, [])

    def test_malformed_results_and_collector_transport_failure_invalidate_not_succeed(self):
        for mode in ("malformed_result", "consumer_failure"):
            with self.subTest(mode=mode):
                backend = _LifecycleBackend(self.bundle, mode)
                report = self.run_controlled(backend, name=mode)
                self.assertFalse(report["claim_valid"])
                self.assertTrue(report["audit_errors"])
                self.assertTrue(backend.closed.is_set())

    def test_buffer_rejection_and_ack_ambiguity_remain_explicit_failures(self):
        for mode in ("buffer_full", "ack_error"):
            with self.subTest(mode=mode):
                backend = _LifecycleBackend(self.bundle, mode)
                report = self.run_controlled(backend, name=mode)
                self.assertFalse(report["claim_valid"])
                if mode == "buffer_full":
                    self.assertEqual(report["counts"]["enqueue_failed"], 1)
                    self.assertEqual(report["counts"]["unsent"], 1)
                else:
                    self.assertEqual(report["counts"]["producer_errors"], 1)
                    self.assertEqual(len(report["unknown_ack_ids"]), 1)
                self.assertTrue(backend.closed.is_set())

    def test_encoding_and_producer_exceptions_restore_gc_and_close_collector(self):
        for mode, encode_failure, error in (
            ("valid", True, ValueError),
            ("produce_failure", False, RuntimeError),
        ):
            with self.subTest(mode=mode, encode_failure=encode_failure):
                before, callbacks = gc.isenabled(), list(gc.callbacks)
                backend = _LifecycleBackend(self.bundle, mode)
                with self.assertRaisesRegex(error, "controlled"):
                    self.run_controlled(backend, name=mode, encode_failure=encode_failure)
                self.assertEqual(gc.isenabled(), before)
                self.assertEqual(gc.callbacks, callbacks)
                self.assertTrue(backend.closed.is_set())
                self.assertFalse((self.root / mode / "summary.json").exists())

    def test_failed_consumer_startup_closes_without_entering_timed_gc_policy(self):
        before, callbacks = gc.isenabled(), list(gc.callbacks)
        backend = _LifecycleBackend(self.bundle, "startup_failure")
        with self.assertRaisesRegex(RuntimeError, "did not become ready"):
            self.run_controlled(backend)
        self.assertTrue(backend.closed.is_set())
        self.assertEqual(backend.inputs, [])
        self.assertEqual(gc.isenabled(), before)
        self.assertEqual(gc.callbacks, callbacks)

    def test_collector_close_failure_is_not_a_valid_measurement(self):
        backend = _LifecycleBackend(self.bundle, "close_failure")
        with patch("threading.excepthook"):
            report = self.run_controlled(backend)
        self.assertFalse(report["claim_valid"])
        self.assertTrue(any("close" in error for error in report["audit_errors"]))

    def test_source_guards_fail_before_constructing_any_kafka_client(self):
        invalid_rows = (
            ("", {}, "empty"),
            ("{bad json}\n", {}, "source line 1"),
            ((json.dumps(self.row) + "\n") * 2, {}, "duplicate"),
            (json.dumps(self.row | {"features": {"unknown": 1}}) + "\n", {}, "unknown"),
            (
                json.dumps(self.row) + "\n" + json.dumps(self.row | {"event_id": "second"}) + "\n",
                {"max_records": 1},
                "record bound",
            ),
            (
                json.dumps(self.row)
                + "\n"
                + json.dumps(
                    self.row | {"event_id": "earlier", "event_time": "2019-01-01T00:00:00Z"}
                )
                + "\n",
                {},
                "chronological",
            ),
        )
        with (
            patch("confluent_kafka.Consumer") as consumer,
            patch("confluent_kafka.Producer") as producer,
        ):
            for index, (content, options, reason) in enumerate(invalid_rows):
                with self.subTest(reason=reason):
                    self.data.write_text(content, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, reason):
                        run_benchmark(
                            self.data,
                            self.bundle_path,
                            "fake:9092",
                            "requests",
                            "results",
                            self.root / f"invalid-{index}",
                            rate=1,
                            warmup_seconds=0,
                            measure_seconds=1,
                            drain_seconds=0.1,
                            **options,
                        )
            consumer.assert_not_called()
            producer.assert_not_called()

    def test_existing_output_and_client_construction_failure_preserve_setup_boundaries(self):
        output = self.root / "existing"
        output.mkdir()
        marker = output / "earlier-evidence.txt"
        marker.write_text("retain earlier evidence", encoding="utf-8")
        with patch("ctr_platform.benchmark.load_bundle") as loader:
            with self.assertRaises(FileExistsError):
                run_benchmark(
                    self.data, self.bundle_path, "fake:9092", "requests", "results", output
                )
            loader.assert_not_called()
        self.assertEqual(marker.read_text(encoding="utf-8"), "retain earlier evidence")
        before, callbacks = gc.isenabled(), list(gc.callbacks)
        with (
            patch(
                "confluent_kafka.Producer",
                side_effect=ValueError("controlled invalid client configuration"),
            ),
            patch("confluent_kafka.Consumer") as consumer,
        ):
            with self.assertRaisesRegex(ValueError, "invalid client configuration"):
                run_benchmark(
                    self.data,
                    self.bundle_path,
                    "fake:9092",
                    "requests",
                    "results",
                    self.root / "failed-client",
                )
            consumer.assert_not_called()
        self.assertEqual(gc.isenabled(), before)
        self.assertEqual(gc.callbacks, callbacks)


class ObservationClosureTests(unittest.TestCase):
    """No training or broker: a fake model and clock prove lifecycle boundaries."""

    def setUp(self):
        from types import SimpleNamespace

        BenchmarkHarnessTests.setUp(self)
        self.bundle_path = self.root / "unused-bundle"
        self.bundle = SimpleNamespace(
            bundle_id="bundle",
            predict=lambda rows: [0.2] * len(rows),
            validate_row=lambda row: None,
        )
        for target, value in (
            ("ctr_platform.benchmark.load_bundle", self.bundle),
            ("ctr_platform.benchmark._snapshot_reproducibility", {}),
        ):
            context = patch(target, return_value=value)
            context.start()
            self.addCleanup(context.stop)

    run_controlled = BenchmarkHarnessTests.run_controlled

    def test_observation_runtime_is_closed_before_merge_and_summary(self):
        from ctr_platform.benchmark import summarize as original_summary
        from ctr_platform.trace_io import merge_audit_spools

        backend = _LifecycleBackend(self.bundle)
        order = []

        def runtime_closed():
            self.assertTrue(backend.closed.is_set())
            self.assertTrue(backend.producer_closed.is_set())
            order.append("runtime_closed")

        def merge(*args):
            self.assertEqual(order, ["runtime_closed"])
            order.append("merge")
            backend.now += 900_000_000
            return merge_audit_spools(*args)

        def summary(*args, **kwargs):
            self.assertEqual(order, ["runtime_closed", "merge"])
            order.append("summary")
            return original_summary(*args, **kwargs)

        with (
            patch("ctr_platform.trace_io.merge_audit_spools", side_effect=merge),
            patch("ctr_platform.benchmark.summarize", side_effect=summary),
        ):
            report = self.run_controlled(
                backend, audit_writer_mode="queued", on_capture_closed=runtime_closed
            )
        clock = report["measurement_clock"]
        self.assertEqual(order, ["runtime_closed", "merge", "summary"])
        self.assertLess(
            clock["observation_end"]["monotonic_ns"], clock["paired_end"]["monotonic_ns"]
        )
        self.assertTrue(report["audit_io"]["capture_complete"])

    def test_producer_teardown_callback_cannot_upgrade_unknown_ack(self):
        backend = _LifecycleBackend(self.bundle, "ack_on_close")
        report = self.run_controlled(backend)
        self.assertTrue(backend.producer_closed.is_set())
        self.assertEqual(report["counts"]["input_acknowledged"], 0)
        self.assertEqual(report["counts"]["producer_errors"], 0)
        self.assertEqual(len(report["unknown_ack_ids"]), 1)
        self.assertEqual(report["observation_closure"]["excluded_delivery_callbacks"], 1)
        self.assertEqual(report["audit_io"]["roles"]["source"]["records"], 1)
        self.assertFalse(report["claim_valid"])

    def test_collector_poll_crossing_original_drain_does_not_extend_capture(self):
        backend = _LifecycleBackend(self.bundle, "result_after_drain")
        report = self.run_controlled(backend)
        self.assertEqual(report["counts"]["completed"], 0)
        self.assertEqual(report["observation_closure"]["excluded_results_after_drain"], 1)
        self.assertEqual(report["counts"]["input_acknowledged"], 0)
        self.assertFalse(report["claim_valid"])

    def test_consumer_construction_failure_still_closes_source_producer(self):
        producer = MagicMock()
        producer.close.return_value = True
        with (
            patch("confluent_kafka.Producer", return_value=producer),
            patch(
                "confluent_kafka.Consumer",
                side_effect=RuntimeError("controlled consumer constructor"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "consumer constructor"):
                run_benchmark(
                    self.data,
                    self.bundle_path,
                    "fake:9092",
                    "requests",
                    "results",
                    self.root / "setup-failure",
                    rate=1,
                    warmup_seconds=0,
                    measure_seconds=1,
                    drain_seconds=0.1,
                )
        producer.purge.assert_not_called()
        producer.close.assert_called_once_with()

    def test_ordinary_source_close_failure_invalidates_saved_measurement(self):
        backend = _LifecycleBackend(self.bundle, "producer_close_failure")
        report = self.run_controlled(backend)
        self.assertFalse(report["claim_valid"])
        self.assertFalse(report["observation_closure"]["producer_closed"])
        self.assertTrue(any("producer cleanup failed" in error for error in report["audit_errors"]))

    def test_unjoinable_source_close_is_fatal_not_an_ordinary_case_failure(self):
        from ctr_platform.benchmark import SOURCE_CLOSE_TIMEOUT_S, _close_source_producer
        from ctr_platform.trace_io import FatalAuditCleanupError

        with patch("ctr_platform.benchmark.threading.Thread") as thread:
            thread.return_value.is_alive.return_value = True
            with self.assertRaises(FatalAuditCleanupError):
                _close_source_producer(MagicMock())
            thread.return_value.join.assert_called_once_with(timeout=SOURCE_CLOSE_TIMEOUT_S)

    def test_unstarted_consumer_close_accepts_none_but_unjoinable_actor_is_fatal(self):
        from ctr_platform.benchmark import SOURCE_CLOSE_TIMEOUT_S, _close_source_client
        from ctr_platform.trace_io import FatalAuditCleanupError

        consumer = MagicMock()
        consumer.close.return_value = None
        _close_source_client(consumer, "unstarted consumer")
        consumer.close.assert_called_once_with()
        with patch("ctr_platform.benchmark.threading.Thread") as thread:
            thread.return_value.is_alive.return_value = True
            with self.assertRaisesRegex(FatalAuditCleanupError, "unstarted consumer"):
                _close_source_client(consumer, "unstarted consumer")
            thread.return_value.join.assert_called_once_with(timeout=SOURCE_CLOSE_TIMEOUT_S)

    def test_unjoinable_collector_is_fatal_not_recoverable(self):
        from threading import Thread
        from types import SimpleNamespace

        from ctr_platform.trace_io import FatalAuditCleanupError

        def factory(*args, **kwargs):
            actor = Thread(*args, **kwargs)
            if kwargs.get("name") == "kafka-result-collector":
                # Execute/close a real tiny collector, but report failure to reap.
                return SimpleNamespace(start=actor.start, join=actor.join, is_alive=lambda: True)
            return actor

        backend = _LifecycleBackend(self.bundle)
        with patch("ctr_platform.benchmark.threading.Thread", side_effect=factory):
            with self.assertRaisesRegex(FatalAuditCleanupError, "collector did not stop"):
                self.run_controlled(backend)
        self.assertTrue(backend.producer_closed.is_set())
        self.assertFalse((self.root / "measurement" / "summary.json").exists())

    def test_unjoinable_collector_preserves_existing_fatal_identity_and_ordinary_cause(self):
        from threading import Thread
        from types import SimpleNamespace

        from ctr_platform.trace_io import FatalAuditCleanupError

        def factory(*args, **kwargs):
            actor = Thread(*args, **kwargs)
            if kwargs.get("name") == "kafka-result-collector":
                return SimpleNamespace(start=actor.start, join=actor.join, is_alive=lambda: True)
            return actor

        for index, original in enumerate(
            (KeyboardInterrupt("source interrupted"), ValueError("source failed"))
        ):
            backend = _LifecycleBackend(self.bundle)
            backend.produce = MagicMock(side_effect=original)
            with (
                self.subTest(original=type(original).__name__),
                patch("ctr_platform.benchmark.threading.Thread", side_effect=factory),
            ):
                with self.assertRaises(BaseException) as raised:
                    self.run_controlled(backend, name=f"unreaped-{index}")
                if isinstance(original, Exception):
                    self.assertIsInstance(raised.exception, FatalAuditCleanupError)
                    self.assertIs(raised.exception.__cause__, original)
                else:
                    self.assertIs(raised.exception, original)
                    self.assertTrue(any("collector" in note for note in original.__notes__))
            self.assertTrue(backend.producer_closed.is_set())

    def test_capture_callback_failure_never_creates_merged_or_summary_success(self):
        backend = _LifecycleBackend(self.bundle)

        def failure():
            raise RuntimeError("controlled runtime closure failure")

        with self.assertRaisesRegex(RuntimeError, "runtime closure failure"):
            self.run_controlled(backend, audit_writer_mode="queued", on_capture_closed=failure)
        self.assertTrue(backend.closed.is_set())
        self.assertTrue(backend.producer_closed.is_set())
        self.assertTrue((self.root / "measurement" / "audit_seal.json").exists())
        self.assertFalse((self.root / "measurement" / "observations.jsonl").exists())
        self.assertFalse((self.root / "measurement" / "summary.json").exists())


if __name__ == "__main__":
    unittest.main()
