"""Scripted clients establish worker ordering, not Kafka performance/durability."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from confluent_kafka import TopicPartition

from ctr_platform.accounting import Deadline, ScoreIdentity
from ctr_platform.wire import ScoreJob, decode_result
from ctr_platform.worker import WorkerConfig, process_batch, run_worker


class Message:
    def __init__(self, value, partition=0, offset=0, error=None):
        self.payload, self.part, self.off, self.err = value, partition, offset, error

    def value(self):
        return self.payload

    def topic(self):
        return "requests"

    def partition(self):
        return self.part

    def offset(self):
        return self.off

    def error(self):
        return self.err


class Producer:
    def __init__(self, events):
        self.events = events
        self.records = []
        self.callbacks = []
        self.delivery_error = None
        self.flush_remaining = 0
        self.enqueue_error = None

    def produce(self, topic, *, key, value, on_delivery):
        if self.enqueue_error:
            raise self.enqueue_error
        self.events.append("produce")
        self.records.append((topic, key, value))
        self.callbacks.append(on_delivery)

    def poll(self, timeout):
        return 0

    def flush(self, timeout):
        self.events.append("flush")
        if self.flush_remaining:
            return self.flush_remaining
        for callback in self.callbacks:
            self.events.append("ack")
            callback(self.delivery_error, None)
        self.callbacks.clear()
        return 0


class Consumer:
    def __init__(self, events):
        self.events = events
        self.commits = []
        self.commit_error = None

    def commit(self, *, offsets, asynchronous):
        self.events.append("commit")
        self.commits.append(offsets)
        assert asynchronous is False
        if self.commit_error:
            raise self.commit_error
        return offsets


class Bundle:
    bundle_id = "bundle-1"
    feature_schema = {"number": "numeric"}

    def __init__(self):
        self.calls = []
        self.failure = None
        self.invalid_output = False

    def validate_row(self, row):
        value = row.get("number")
        if (
            set(row) != {"number"}
            or isinstance(value, bool)
            or (value is not None and not isinstance(value, (int, float)))
        ):
            raise ValueError("model feature contract")

    def predict(self, rows):
        self.calls.append(rows)
        if self.failure:
            raise self.failure
        if self.invalid_output:
            return np.asarray([float("nan")] * len(rows))
        return np.asarray([0.5 if row["number"] is None else row["number"] / 10 for row in rows])


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.producer = Producer(self.events)
        self.consumer = Consumer(self.events)
        self.bundle = Bundle()
        self.config = WorkerConfig("localhost:9092", "workers", "requests", "results", "dlq")

    def job(self, event, number=2, *, emitted=900, ttl=500, bundle="bundle-1"):
        return ScoreJob(
            ScoreIdentity("run", event, bundle), Deadline(emitted, ttl), {"number": number}
        ).to_bytes()

    def process(self, messages, **kwargs):
        return process_batch(
            messages,
            self.bundle,
            self.consumer,
            self.producer,
            self.config,
            clock_ns=lambda: 1000,
            **kwargs,
        )

    def test_one_vector_call_and_acknowledgements_precede_safe_commits(self):
        messages = [
            Message(self.job("first", 2), offset=3),
            Message(self.job("second", 8), partition=1, offset=10),
            Message(self.job("third", 4), offset=7),
        ]
        stats = self.process(messages)
        self.assertEqual(len(self.bundle.calls), 1)
        self.assertEqual([row["number"] for row in self.bundle.calls[0]], [2, 8, 4])
        self.assertEqual(stats.consumed, 3)
        self.assertEqual(stats.scored, 3)
        offsets = {(item.topic, item.partition): item.offset for item in self.consumer.commits[0]}
        self.assertEqual(offsets, {("requests", 0): 8, ("requests", 1): 11})
        self.assertEqual(self.events[-1], "commit")
        self.assertEqual(self.events.count("ack"), 3)
        results = [
            decode_result(value) for topic, _, value in self.producer.records if topic == "results"
        ]
        self.assertEqual([result.probability for result in results], [0.2, 0.8, 0.4])
        self.assertEqual(
            [result.identity.event_id for result in results], ["first", "second", "third"]
        )
        self.assertTrue(all(result.batch_size == 3 for result in results))

    def test_scoring_mode_changes_only_prediction_grouping_not_kafka_batch_commit(self):
        messages = [
            Message(self.job("first", 2), offset=3),
            Message(self.job("second", 8), partition=1, offset=10),
        ]
        outcomes = {}
        for mode, expected_calls, timer, expected_durations, expected_sizes in (
            ("vectorized", 1, [10, 30], [20, 20], [2, 2]),
            ("per_record", 2, [10, 30, 40, 70], [20, 30], [1, 1]),
        ):
            with self.subTest(mode=mode):
                events = []
                producer, consumer, bundle = Producer(events), Consumer(events), Bundle()
                config = WorkerConfig(
                    "localhost:9092",
                    "workers",
                    "requests",
                    "results",
                    "dlq",
                    batch_size=64,
                    scoring_mode=mode,
                )
                with patch("ctr_platform.worker.time.perf_counter_ns", side_effect=timer):
                    stats = process_batch(
                        messages, bundle, consumer, producer, config, clock_ns=lambda: 1000
                    )
                self.assertEqual(len(bundle.calls), expected_calls)
                self.assertEqual(
                    [len(rows) for rows in bundle.calls], [2] if mode == "vectorized" else [1, 1]
                )
                results = [decode_result(value) for _topic, _key, value in producer.records]
                self.assertEqual([result.scoring_ns for result in results], expected_durations)
                self.assertEqual([result.batch_size for result in results], expected_sizes)
                self.assertEqual(len(consumer.commits), 1)
                self.assertEqual(events.count("flush"), 1)
                self.assertEqual(events.count("ack"), 2)
                self.assertEqual(events[-1], "commit")
                outcomes[mode] = (
                    stats,
                    [result.probability for result in results],
                    [result.identity for result in results],
                    [(item.topic, item.partition, item.offset) for item in consumer.commits[0]],
                )
        self.assertEqual(outcomes["vectorized"], outcomes["per_record"])

    def test_invalid_scoring_modes_fail_before_work(self):
        for invalid in ("per_batch", "", None, True, 1):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                WorkerConfig(
                    "localhost:9092", "workers", "requests", "results", "dlq", scoring_mode=invalid
                )

    def test_malformed_expired_and_invalid_neighbours_do_not_poison_valid_rows(self):
        messages = [
            Message(self.job("good"), offset=0),
            Message(self.job("expired", emitted=0, ttl=100), offset=1),
            Message(self.job("bad-feature", "wrong"), offset=2),
            Message(b"not JSON", offset=3),
            Message(self.job("wrong-bundle", bundle="other"), offset=4),
            Message(None, offset=5),
        ]
        stats = self.process(messages)
        self.assertEqual(
            (stats.consumed, stats.scored, stats.expired, stats.invalid, stats.dead_lettered),
            (6, 1, 1, 1, 3),
        )
        self.assertEqual(len(self.bundle.calls), 1)
        self.assertEqual(len(self.bundle.calls[0]), 1)
        results = [
            decode_result(value) for topic, _, value in self.producer.records if topic == "results"
        ]
        self.assertEqual(
            {item.identity.event_id: item.status for item in results},
            {"good": "scored", "expired": "expired", "bad-feature": "invalid"},
        )
        self.assertEqual(self.consumer.commits[0][0].offset, 6)
        dlq = [json.loads(value) for topic, _, value in self.producer.records if topic == "dlq"]
        self.assertEqual(len(dlq), 3)
        self.assertIsNone(dlq[-1]["payload_bytes"])

    def test_expired_and_invalid_only_batch_does_not_invoke_model(self):
        self.process(
            [
                Message(self.job("expired", emitted=0, ttl=100)),
                Message(self.job("invalid", "bad"), offset=1),
            ]
        )
        self.assertEqual(self.bundle.calls, [])

    def test_normalized_float_numeric_feature_is_a_valid_scoring_job(self):
        stats = self.process([Message(self.job("numeric-float", number=2.5))])
        self.assertEqual(stats.scored, 1)
        self.assertEqual(decode_result(self.producer.records[0][2]).probability, 0.25)

    def test_delivery_failure_and_incomplete_flush_never_commit(self):
        for failure in ("delivery", "pending"):
            with self.subTest(failure=failure):
                self.setUp()
                if failure == "delivery":
                    self.producer.delivery_error = RuntimeError("broker rejected")
                else:
                    self.producer.flush_remaining = 1
                with self.assertRaises((RuntimeError, TimeoutError)):
                    self.process([Message(self.job("event"))])
                self.assertEqual(self.consumer.commits, [])

    def test_enqueue_and_inference_failure_never_commit(self):
        self.producer.enqueue_error = RuntimeError("enqueue failed")
        with self.assertRaises(RuntimeError):
            self.process([Message(self.job("event"))])
        self.assertEqual(self.consumer.commits, [])
        self.setUp()
        self.bundle.failure = RuntimeError("inference failed")
        with self.assertRaises(RuntimeError):
            self.process([Message(self.job("event"))])
        self.assertEqual(self.consumer.commits, [])
        self.assertEqual(self.producer.records, [])

    def test_crash_hook_is_after_ack_and_before_commit(self):
        def crash():
            self.assertEqual(self.events[-1], "ack")
            self.assertEqual(self.consumer.commits, [])
            raise RuntimeError("injected crash")

        with self.assertRaisesRegex(RuntimeError, "injected"):
            self.process([Message(self.job("event"))], after_outputs_acked=crash)
        self.assertEqual(self.consumer.commits, [])

    def test_nonincreasing_offsets_fail_before_any_output(self):
        for offsets in ((2, 2), (3, 1)):
            with self.subTest(offsets=offsets):
                self.setUp()
                with self.assertRaises(ValueError):
                    self.process(
                        [
                            Message(self.job(str(index)), offset=offset)
                            for index, offset in enumerate(offsets)
                        ]
                    )
                self.assertEqual(self.producer.records, [])
                self.assertEqual(self.consumer.commits, [])

    def test_model_invalid_output_and_commit_failures_are_not_silent(self):
        self.bundle.invalid_output = True
        with self.assertRaises(RuntimeError):
            self.process([Message(self.job("event"))])
        self.assertEqual(self.consumer.commits, [])
        self.setUp()
        self.consumer.commit_error = RuntimeError("fenced member")
        with self.assertRaisesRegex(RuntimeError, "fenced"):
            self.process([Message(self.job("event"))])
        self.assertEqual(self.events[-1], "commit")

    def test_configuration_and_batch_bounds(self):
        for kwargs in (
            {"batch_size": 0},
            {"batch_size": True},
            {"batch_wait_ms": 0},
            {"ack_timeout_s": float("nan")},
            {"input_topic": "results"},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, TypeError)):
                values = dict(
                    bootstrap_servers="localhost:9092",
                    group_id="workers",
                    input_topic="requests",
                    output_topic="results",
                    dlq_topic="dlq",
                )
                values.update(kwargs)
                WorkerConfig(**values)
        self.config = WorkerConfig(
            "localhost:9092", "workers", "requests", "results", "dlq", batch_size=1
        )
        with self.assertRaises(ValueError):
            self.process([Message(self.job("first")), Message(self.job("second"), offset=1)])

    def test_missing_callbacks_and_partition_commit_errors_fail_explicitly(self):
        self.producer.flush = lambda timeout: 0
        with self.assertRaises(TimeoutError):
            self.process([Message(self.job("event"))])
        self.assertEqual(self.consumer.commits, [])
        self.setUp()
        self.consumer.commit = lambda **kwargs: [
            SimpleNamespace(topic="requests", partition=0, offset=1, error="rejected")
        ]
        with self.assertRaisesRegex(RuntimeError, "partition commit"):
            self.process([Message(self.job("event"))])

    def test_finite_worker_caps_final_batch_and_does_not_discard_readiness_record(self):
        consumer = self.consumer
        remaining = [Message(self.job(str(index)), offset=index) for index in range(4)]
        requested = []
        assigned = []
        closed = []
        assignment_callback = None

        def subscribe(topics, *, on_assign):
            nonlocal assignment_callback
            self.assertEqual(topics, ["requests"])
            assignment_callback = on_assign

        def consume(*, num_messages, timeout):
            if not assigned:
                assignment_callback(consumer, [TopicPartition("requests", 0)])
            requested.append(num_messages)
            batch = remaining[:num_messages]
            del remaining[:num_messages]
            return batch

        consumer.subscribe = subscribe
        consumer.incremental_assign = lambda partitions: assigned.extend(partitions)
        consumer.consume = consume
        consumer.close = lambda: closed.append(True)
        config = WorkerConfig(
            "localhost:9092", "workers", "requests", "results", "dlq", batch_size=2
        )
        with tempfile.TemporaryDirectory() as temporary:
            ready_file = Path(temporary) / "ready.json"
            with (
                patch("ctr_platform.worker.load_bundle", return_value=self.bundle),
                patch("ctr_platform.worker.Consumer", return_value=consumer) as consumer_factory,
                patch("ctr_platform.worker.Producer", return_value=self.producer),
            ):
                stats = run_worker(
                    "unused-model-path", config, max_records=3, ready_file=ready_file
                )
            self.assertEqual(json.loads(ready_file.read_text())["assignment"], [["requests", 0]])
        self.assertEqual(stats.consumed, 3)
        self.assertEqual(requested, [2, 1])
        self.assertEqual(len(remaining), 1)
        self.assertEqual(len(self.producer.records), 3)
        self.assertEqual(closed, [True])
        effective = consumer_factory.call_args.args[0]
        self.assertFalse(effective["enable.auto.commit"])
        self.assertFalse(effective["enable.auto.offset.store"])


if __name__ == "__main__":
    unittest.main()
