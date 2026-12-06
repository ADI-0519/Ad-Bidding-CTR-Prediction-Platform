"""Durable collector ordering and replay tests; fake Kafka, real SQLite."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from confluent_kafka import TopicPartition

from ctr_platform.accounting import Deadline, ScoreIdentity
from ctr_platform.collector import collect_batch, run_collector
from ctr_platform.store import ResultStore
from ctr_platform.wire import ScoreResult, SourcePosition


class Message:
    def __init__(self, payload, offset=0, partition=0, error=None, topic="results"):
        self.payload, self.off, self.part, self.err, self.name = (
            payload,
            offset,
            partition,
            error,
            topic,
        )

    def value(self):
        return self.payload

    def topic(self):
        return self.name

    def partition(self):
        return self.part

    def offset(self):
        return self.off

    def error(self):
        return self.err


class Consumer:
    def __init__(self):
        self.commits = []
        self.failure = None
        self.closed = False

    def commit(self, *, offsets, asynchronous):
        assert asynchronous is False
        self.commits.append(offsets)
        if self.failure:
            raise self.failure
        return offsets

    def close(self):
        self.closed = True


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "results.sqlite3"
        self.consumer = Consumer()
        self.identity = ScoreIdentity("run", "event", "bundle")

    def result(self, event="event"):
        return ScoreResult(
            ScoreIdentity("run", event, "bundle"),
            Deadline(1000, 100),
            "scored",
            SourcePosition("requests", 4, 19),
            1010,
            1050,
            probability=0.2,
        )

    def test_sql_is_committed_before_kafka_and_output_coordinates_key_delivery(self):
        original_commit = self.consumer.commit

        def inspect_commit(**kwargs):
            with closing(sqlite3.connect(self.path)) as connection:
                self.assertEqual(
                    2, connection.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0]
                )
            return original_commit(**kwargs)

        self.consumer.commit = inspect_commit
        messages = [
            Message(self.result().to_bytes(), offset=2),
            Message(self.result("other").to_bytes(), partition=1, offset=8),
        ]
        with ResultStore(self.path) as store:
            count = collect_batch(
                messages, self.consumer, store, clock_ns=lambda: 1099, expected_topic="results"
            )
            self.assertEqual(2, count)
            self.assertEqual(2, store.count())
        offsets = {(item.topic, item.partition): item.offset for item in self.consumer.commits[0]}
        self.assertEqual({("results", 0): 3, ("results", 1): 9}, offsets)

    def test_hook_crash_replay_keeps_original_observed_time_without_extra_row(self):
        messages = [Message(self.result().to_bytes())]

        def crash():
            raise RuntimeError("crash before Kafka commit")

        with ResultStore(self.path) as store:
            with self.assertRaisesRegex(RuntimeError, "crash"):
                collect_batch(
                    messages, self.consumer, store, clock_ns=lambda: 1099, after_stored=crash
                )
            self.assertEqual([], self.consumer.commits)
            self.assertEqual(1, store.count())
        with ResultStore(self.path) as store:
            self.assertEqual(
                1, collect_batch(messages, self.consumer, store, clock_ns=lambda: 1200)
            )
            self.assertEqual(1, store.count())
            self.assertTrue(store.summary(self.identity)["on_time"])
            self.assertEqual(1099, store.summary(self.identity)["first_score_at_ns"])

    def test_malformed_result_or_bad_source_prevents_whole_batch_commit(self):
        for bad in (
            Message(b"not JSON", offset=1),
            Message(None, offset=1),
            Message(self.result().to_bytes(), offset=1, topic="wrong"),
            Message(self.result().to_bytes(), offset=1, error="broker error"),
        ):
            with self.subTest(bad=bad), ResultStore(self.path) as store:
                with self.assertRaises((ValueError, TypeError, RuntimeError)):
                    collect_batch(
                        [Message(self.result().to_bytes()), bad],
                        self.consumer,
                        store,
                        clock_ns=lambda: 1099,
                        expected_topic="results",
                    )
                self.assertEqual(0, store.count())
                self.assertEqual([], self.consumer.commits)

    def test_sql_failure_or_commit_error_never_skips_delivery(self):
        messages = [Message(self.result().to_bytes())]
        with ResultStore(self.path) as store:
            with patch.object(store, "record", side_effect=sqlite3.OperationalError("disk full")):
                with self.assertRaises(sqlite3.OperationalError):
                    collect_batch(messages, self.consumer, store, clock_ns=lambda: 1099)
            self.assertEqual([], self.consumer.commits)
            self.consumer.failure = RuntimeError("fenced")
            with self.assertRaisesRegex(RuntimeError, "fenced"):
                collect_batch(messages, self.consumer, store, clock_ns=lambda: 1099)
            self.assertEqual(1, store.count())

    def test_empty_batch_has_no_side_effects(self):
        with ResultStore(self.path) as store:
            with patch.object(store, "record") as record:
                self.assertEqual(
                    0,
                    collect_batch(
                        [], self.consumer, store, clock_ns=lambda: self.fail("clock read")
                    ),
                )
                record.assert_not_called()
            self.assertEqual([], self.consumer.commits)

    def test_nonincreasing_offsets_and_incomplete_commit_return_fail(self):
        with ResultStore(self.path) as store:
            with self.assertRaises(ValueError):
                collect_batch(
                    [
                        Message(self.result().to_bytes(), offset=2),
                        Message(self.result().to_bytes(), offset=1),
                    ],
                    self.consumer,
                    store,
                    clock_ns=lambda: 1099,
                )
            self.consumer.commit = lambda **kwargs: None
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                collect_batch(
                    [Message(self.result().to_bytes())], self.consumer, store, clock_ns=lambda: 1099
                )
            self.assertEqual(1, store.count())

    def test_duplicate_partition_commit_ack_cannot_hide_missing_partition(self):
        self.consumer.commit = lambda **kwargs: [
            TopicPartition("results", 0, 1),
            TopicPartition("results", 0, 1),
        ]
        with ResultStore(self.path) as store:
            with self.assertRaisesRegex(RuntimeError, "unexpected"):
                collect_batch(
                    [
                        Message(self.result().to_bytes()),
                        Message(self.result("other").to_bytes(), partition=1),
                    ],
                    self.consumer,
                    store,
                    clock_ns=lambda: 1099,
                )
            self.assertEqual(2, store.count())

    def test_finite_runner_does_not_discard_readiness_record_or_exceed_limit(self):
        remaining = [
            Message(self.result(str(index)).to_bytes(), offset=index) for index in range(4)
        ]
        calls = []
        assigned = []
        consumer = self.consumer

        def subscribe(topics, *, on_assign):
            consumer.assignment_callback = on_assign

        def consume(*, num_messages, timeout):
            if not assigned:
                consumer.assignment_callback(consumer, [TopicPartition("results", 0)])
            calls.append(num_messages)
            batch = remaining[:num_messages]
            del remaining[:num_messages]
            return batch

        consumer.subscribe = subscribe
        consumer.incremental_assign = lambda partitions: assigned.extend(partitions)
        consumer.consume = consume
        ready = Path(self.temporary.name) / "ready.json"
        with patch("ctr_platform.collector.Consumer", return_value=consumer) as factory:
            count = run_collector(
                self.path, "localhost:9092", "sink", "results", max_records=3, ready_file=ready
            )
        self.assertEqual(3, count)
        self.assertEqual([3], calls)
        self.assertEqual(1, len(remaining))
        self.assertTrue(ready.exists())
        self.assertTrue(consumer.closed)
        settings = factory.call_args.args[0]
        self.assertFalse(settings["enable.auto.commit"])
        self.assertFalse(settings["enable.auto.offset.store"])
        with ResultStore(self.path) as store:
            self.assertEqual(3, store.count())

    def test_stop_marker_closes_idle_runner_and_stale_markers_refused(self):
        stop = Path(self.temporary.name) / "stop"
        consumer = self.consumer
        consumer.subscribe = lambda topics, **kwargs: None
        consumer.consume = lambda **kwargs: stop.write_text("stop") and []
        with patch("ctr_platform.collector.Consumer", return_value=consumer):
            self.assertEqual(
                0, run_collector(self.path, "localhost:9092", "sink", "results", stop_file=stop)
            )
        self.assertTrue(consumer.closed)
        with self.assertRaises(FileExistsError):
            run_collector(self.path, "localhost:9092", "sink", "results", stop_file=stop)


if __name__ == "__main__":
    unittest.main()
