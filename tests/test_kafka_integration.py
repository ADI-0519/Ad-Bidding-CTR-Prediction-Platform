"""Opt-in real broker tests; no mocked transport durability claims."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from confluent_kafka import Consumer, Producer, TopicPartition

from ctr_platform.accounting import Deadline, ScoreIdentity, reconcile
from ctr_platform.collector import collect_batch
from ctr_platform.experiment import run_experiment
from ctr_platform.kafka import TopicSet, consumer_settings, create_topics, producer_settings
from ctr_platform.model import load_bundle
from ctr_platform.store import ResultStore
from ctr_platform.training import TrainingConfig, train
from ctr_platform.wire import ScoreJob, SourcePosition, decode_result
from ctr_platform.worker import WorkerConfig, process_batch
from tests.support import fixture_splits, write_fixture

BOOTSTRAP = os.environ.get("CTR_KAFKA_BOOTSTRAP")


def consume_count(consumer, count: int, *, timeout: float = 15) -> list:
    messages = []
    deadline = time.monotonic() + timeout
    while len(messages) < count and time.monotonic() < deadline:
        message = consumer.poll(0.1)
        if message is not None:
            if message.error():
                raise RuntimeError(message.error())
            messages.append(message)
    if len(messages) != count:
        raise AssertionError(f"expected {count} Kafka records, observed {len(messages)}")
    return messages


def await_assignment(consumer) -> None:
    deadline = time.monotonic() + 15
    while not consumer.assignment() and time.monotonic() < deadline:
        message = consumer.poll(0.1)
        if message is not None:
            raise AssertionError("readiness must precede test publication")
    if not consumer.assignment():
        raise AssertionError("Kafka consumer was not assigned")


@pytest.mark.kafka
@unittest.skipUnless(BOOTSTRAP, "set CTR_KAFKA_BOOTSTRAP to run real-broker tests")
class KafkaIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory()
        cls.bundle_path = Path(cls.temporary.name) / "bundle"
        train(
            fixture_splits(),
            {"purpose": "software fixture only"},
            cls.bundle_path,
            TrainingConfig(n_features=128, max_rounds=8, early_stopping_rounds=2),
        )
        cls.bundle = load_bundle(cls.bundle_path)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def setUp(self) -> None:
        self.prefix = f"accept-{uuid4().hex[:12]}"
        self.topics = TopicSet.named(self.prefix)
        create_topics(BOOTSTRAP, self.topics, partitions=2)
        self.group = f"{self.prefix}-workers"
        self.config = WorkerConfig(
            BOOTSTRAP,
            self.group,
            self.topics.input,
            self.topics.output,
            self.topics.dlq,
            batch_size=16,
        )
        self.publisher = Producer(producer_settings(BOOTSTRAP, f"{self.prefix}-source"))
        self.output = Producer(producer_settings(BOOTSTRAP, f"{self.prefix}-worker"))
        self.input = self.consumer(self.topics.input, self.group)
        self.results = self.consumer(self.topics.output, f"{self.prefix}-audit")
        self.deadletters = self.consumer(self.topics.dlq, f"{self.prefix}-dlq")

    def consumer(self, topic: str, group: str):
        consumer = Consumer(consumer_settings(BOOTSTRAP, group))
        consumer.subscribe([topic])
        self.addCleanup(consumer.close)
        return consumer

    def job(self, event: str, *, features=None, ttl_ns=60_000_000_000, emitted=None, bundle=None):
        return ScoreJob(
            ScoreIdentity(self.prefix, event, bundle or self.bundle.bundle_id),
            Deadline(time.time_ns() if emitted is None else emitted, ttl_ns),
            {"site": "news", "count": 2.0} if features is None else features,
        )

    def publish(self, values: list[bytes]) -> None:
        errors = []
        for index, value in enumerate(values):
            self.publisher.produce(
                self.topics.input,
                value=value,
                partition=index % 2,
                on_delivery=lambda error, _message: errors.append(error) if error else None,
            )
        self.assertEqual(self.publisher.flush(10), 0)
        self.assertEqual(errors, [])

    def assert_committed(self, consumer, messages) -> None:
        expected = {}
        for message in messages:
            expected[message.partition()] = max(
                expected.get(message.partition(), 0), message.offset() + 1
            )
        positions = consumer.committed(
            [TopicPartition(self.topics.input, part) for part in expected], timeout=10
        )
        self.assertEqual({item.partition: item.offset for item in positions}, expected)

    def test_real_vector_scoring_and_poison_neighbours_commit_after_dispositions(self) -> None:
        jobs = [
            self.job("good-1"),
            self.job("good-2", features={"site": "shop", "count": None}),
            self.job("expired", emitted=time.time_ns() - 2_000_000, ttl_ns=1_000_000),
            self.job("bad-feature", features={"site": 1.0, "count": 2.0}),
            self.job("wrong-bundle", bundle="not-the-loaded-bundle"),
        ]
        self.publish([job.to_bytes() for job in jobs] + [b"malformed-json"])
        messages = consume_count(self.input, 6)
        stats = process_batch(messages, self.bundle, self.input, self.output, self.config)
        self.assertEqual(
            (stats.scored, stats.expired, stats.invalid, stats.dead_lettered), (2, 1, 1, 2)
        )
        results = [decode_result(message.value()) for message in consume_count(self.results, 4)]
        by_id = {result.identity.event_id: result for result in results}
        expected = self.bundle.predict([job.features for job in jobs[:2]])
        np.testing.assert_allclose(
            [by_id["good-1"].probability, by_id["good-2"].probability], expected, atol=1e-7, rtol=0
        )
        poisons = [json.loads(message.value()) for message in consume_count(self.deadletters, 2)]
        self.assertEqual(
            {item["payload_sha256"] for item in poisons},
            {
                hashlib.sha256(jobs[-1].to_bytes()).hexdigest(),
                hashlib.sha256(b"malformed-json").hexdigest(),
            },
        )
        self.assert_committed(self.input, messages)

    def test_version_two_calibration_maps_match_offline_over_real_kafka(self) -> None:
        from ctr_platform.calibration import CalibrationMap
        from ctr_platform.model import export_calibrated_bundle

        maps = [
            CalibrationMap("raw"),
            CalibrationMap("sigmoid", (0.8, -0.2)),
            CalibrationMap("beta", (0.8, 1.2, 0.1)),
            CalibrationMap("isotonic", (), (0.0, 0.5, 1.0), (0.0, 0.3, 1.0)),
        ]
        for index, calibration in enumerate(maps):
            with (
                self.subTest(method=calibration.method),
                tempfile.TemporaryDirectory() as temporary,
            ):
                path = Path(temporary) / "bundle"
                export_calibrated_bundle(self.bundle_path, calibration, path, {})
                bundle = load_bundle(path)
                jobs = [
                    self.job(f"map-{index}-0", bundle=bundle.bundle_id),
                    self.job(
                        f"map-{index}-1",
                        bundle=bundle.bundle_id,
                        features={"site": "shop", "count": None},
                    ),
                ]
                self.publish([job.to_bytes() for job in jobs])
                messages = consume_count(self.input, len(jobs))
                stats = process_batch(messages, bundle, self.input, self.output, self.config)
                self.assertEqual(stats.scored, len(jobs))
                results = {
                    result.identity.event_id: result
                    for result in (
                        decode_result(m.value()) for m in consume_count(self.results, len(jobs))
                    )
                }
                expected = bundle.predict([job.features for job in jobs])
                np.testing.assert_allclose(
                    [results[job.identity.event_id].probability for job in jobs],
                    expected,
                    atol=1e-7,
                    rtol=0,
                )
                self.assert_committed(self.input, messages)

    def test_saved_tree_prefix_scores_through_real_kafka(self) -> None:
        from ctr_platform.calibration import CalibrationMap
        from ctr_platform.model import export_prefix_bundle

        rounds = min(2, self.bundle.booster.num_boosted_rounds())
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "prefix"
            export_prefix_bundle(
                self.bundle_path,
                rounds,
                CalibrationMap("sigmoid", (0.9, -0.1)),
                self.bundle.coefficients,
                self.bundle.intercept,
                path,
                {"scope": "software fixture only", "lr_selection_sha256": "f" * 64},
            )
            bundle = load_bundle(path)
            self.assertEqual(bundle.booster.num_boosted_rounds(), rounds)
            jobs = [
                self.job("prefix-0", bundle=bundle.bundle_id),
                self.job(
                    "prefix-1", bundle=bundle.bundle_id, features={"site": "shop", "count": None}
                ),
            ]
            self.publish([job.to_bytes() for job in jobs])
            messages = consume_count(self.input, len(jobs))
            stats = process_batch(messages, bundle, self.input, self.output, self.config)
            self.assertEqual(stats.scored, len(jobs))
            results = {
                result.identity.event_id: result
                for result in (
                    decode_result(m.value()) for m in consume_count(self.results, len(jobs))
                )
            }
            np.testing.assert_allclose(
                [results[job.identity.event_id].probability for job in jobs],
                bundle.predict([job.features for job in jobs]),
                atol=1e-7,
                rtol=0,
            )
            self.assert_committed(self.input, messages)

    def test_crash_after_output_before_commit_replays_and_materializes_once(self) -> None:
        job = self.job("replayed")
        self.publish([job.to_bytes()])
        original = consume_count(self.input, 1)

        def crash() -> None:
            raise RuntimeError("injected crash after output acknowledgement")

        with self.assertRaisesRegex(RuntimeError, "injected crash"):
            process_batch(
                original,
                self.bundle,
                self.input,
                self.output,
                self.config,
                after_outputs_acked=crash,
            )
        first = consume_count(self.results, 1)[0]
        database = Path(self.temporary.name) / f"{self.prefix}.sqlite"
        with ResultStore(database) as store:
            self.assertTrue(
                store.record(
                    decode_result(first.value()),
                    SourcePosition(first.topic(), first.partition(), first.offset()),
                    time.time_ns(),
                )
            )
        self.input.close()
        restarted = self.consumer(self.topics.input, self.group)
        replay = consume_count(restarted, 1)
        self.assertEqual(
            (replay[0].partition(), replay[0].offset()),
            (original[0].partition(), original[0].offset()),
        )
        process_batch(replay, self.bundle, restarted, self.output, self.config)
        second = consume_count(self.results, 1)[0]
        with ResultStore(database) as store:
            result = decode_result(second.value())
            position = SourcePosition(second.topic(), second.partition(), second.offset())
            self.assertTrue(store.record(result, position, time.time_ns()))
            self.assertFalse(store.record(result, position, time.time_ns()))
            summary = store.summary(job.identity)
            self.assertEqual(summary["state"], "scored")
            self.assertEqual(summary["duplicate_scores"], 1)
            self.assertTrue(summary["on_time"])
        self.assert_committed(restarted, replay)

    def test_replay_expiry_does_not_erase_previously_observed_success(self) -> None:
        await_assignment(self.input)
        await_assignment(self.results)
        job = self.job("expires-on-replay", ttl_ns=1_000_000_000)
        self.publish([job.to_bytes()])
        original = consume_count(self.input, 1)

        def crash() -> None:
            raise RuntimeError("injected crash")

        with self.assertRaises(RuntimeError):
            process_batch(
                original,
                self.bundle,
                self.input,
                self.output,
                self.config,
                after_outputs_acked=crash,
            )
        first = decode_result(consume_count(self.results, 1)[0].value())
        observed_first = time.time_ns()
        self.assertLessEqual(observed_first, job.deadline.expires_at_ns)
        self.input.close()
        remaining = max(0, (job.deadline.expires_at_ns - time.time_ns()) / 1e9)
        time.sleep(remaining + 0.01)
        restarted = self.consumer(self.topics.input, self.group)
        replay = consume_count(restarted, 1)
        process_batch(replay, self.bundle, restarted, self.output, self.config)
        second = decode_result(consume_count(self.results, 1)[0].value())
        self.assertEqual(second.status, "expired")
        summary = reconcile(
            job.identity,
            job.deadline,
            [first.to_observation(observed_first), second.to_observation(time.time_ns())],
        )
        self.assertEqual(summary.state, "scored")
        self.assertTrue(summary.on_time)
        self.assertTrue(summary.mixed_outcomes)
        self.assert_committed(restarted, replay)

    def test_real_output_publication_failure_never_commits_input(self) -> None:
        self.publish([self.job("output-fails").to_bytes()])
        messages = consume_count(self.input, 1)
        settings = producer_settings(BOOTSTRAP, f"{self.prefix}-failure")
        settings["message.timeout.ms"] = 1_000
        failing = Producer(settings)
        config = WorkerConfig(
            BOOTSTRAP,
            self.group,
            self.topics.input,
            f"{self.prefix}.does-not-exist",
            self.topics.dlq,
            batch_size=16,
            ack_timeout_s=0.1,
        )
        with self.assertRaises((RuntimeError, TimeoutError)):
            process_batch(messages, self.bundle, self.input, failing, config)
        positions = self.input.committed(
            [TopicPartition(self.topics.input, message.partition()) for message in messages],
            timeout=10,
        )
        self.assertTrue(all(item.offset < 0 for item in positions))
        failing.flush(2)

    def test_abrupt_process_exit_after_acknowledgement_replays_uncommitted_input(self) -> None:
        self.input.close()
        ready = Path(self.temporary.name) / f"{self.prefix}.ready"
        script = (
            "import json,os,sys; from pathlib import Path; "
            "from ctr_platform.worker import WorkerConfig,run_worker; "
            "run_worker(sys.argv[1],WorkerConfig(**json.loads(sys.argv[2])),"
            "ready_file=Path(sys.argv[3]),after_outputs_acked=lambda:os._exit(86))"
        )
        environment = {
            **os.environ,
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
        }
        child = subprocess.Popen(
            [
                sys.executable,
                "-c",
                script,
                str(self.bundle_path),
                json.dumps(asdict(self.config)),
                str(ready),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=environment,
        )
        try:
            deadline = time.monotonic() + 20
            while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(ready.exists(), "fault worker must receive a real partition assignment")
            job = self.job("abrupt-exit")
            self.publish([job.to_bytes()])
            self.assertEqual(child.wait(timeout=20), 86)
            first = decode_result(consume_count(self.results, 1)[0].value())
            restarted = self.consumer(self.topics.input, self.group)
            replay = consume_count(restarted, 1, timeout=25)
            self.assertEqual(
                (replay[0].partition(), replay[0].offset()),
                (first.source.partition, first.source.offset),
            )
            process_batch(replay, self.bundle, restarted, self.output, self.config)
            second = decode_result(consume_count(self.results, 1)[0].value())
            summary = reconcile(
                job.identity,
                job.deadline,
                [first.to_observation(time.time_ns()), second.to_observation(time.time_ns())],
            )
            self.assertEqual(summary.duplicate_scores, 1)
            self.assert_committed(restarted, replay)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
            child.stderr.close()

    def test_collector_crash_after_sql_commit_replays_without_duplicate_materialization(
        self,
    ) -> None:
        jobs = [self.job("durable-1"), self.job("durable-2")]
        self.publish([job.to_bytes() for job in jobs])
        inputs = consume_count(self.input, 2)
        process_batch(inputs, self.bundle, self.input, self.output, self.config)
        outputs = consume_count(self.results, 2)
        path = Path(self.temporary.name) / f"{self.prefix}-collector.sqlite"

        def crash() -> None:
            raise RuntimeError("crash after durable SQL commit")

        with ResultStore(path) as store:
            with self.assertRaisesRegex(RuntimeError, "durable SQL"):
                collect_batch(
                    outputs,
                    self.results,
                    store,
                    after_stored=crash,
                    expected_topic=self.topics.output,
                )
            self.assertEqual(store.count(), 2)
            first_times = {
                job.identity.event_id: store.summary(job.identity)["first_score_at_ns"]
                for job in jobs
            }
        self.results.close()
        restarted = self.consumer(self.topics.output, f"{self.prefix}-audit")
        replay = consume_count(restarted, 2)
        self.assertEqual(
            {(message.partition(), message.offset()) for message in replay},
            {(message.partition(), message.offset()) for message in outputs},
        )
        with ResultStore(path) as store:
            self.assertEqual(
                collect_batch(replay, restarted, store, expected_topic=self.topics.output), 2
            )
            self.assertEqual(store.count(), 2)
            for job in jobs:
                summary = store.summary(job.identity)
                self.assertEqual(summary["first_score_at_ns"], first_times[job.identity.event_id])
                self.assertEqual(summary["duplicate_scores"], 0)

    def test_real_supervised_worker_and_source_reconcile_a_bounded_run(self) -> None:
        root = Path(self.temporary.name) / self.prefix
        root.mkdir()
        data, _ = write_fixture(root)
        report = run_experiment(
            data,
            self.bundle_path,
            root / "experiment",
            bootstrap_servers=BOOTSTRAP,
            workers=1,
            batch_size=16,
            rate=20,
            warmup_seconds=1,
            measure_seconds=1,
            # This cold-start functional fixture is not a capacity trial.
            # Production profiles retain their independent 250 ms deadline.
            drain_seconds=5,
            ttl_ms=5000,
            source_encoding_mode="prepared",
            resource_monitor_mode="process",
        )
        self.assertEqual(report["counts"]["scheduled"], 20)
        counts = report["counts"]
        # Phase-end skips are intentional on a shared host. Verify exact,
        # nonvacuous transport accounting, not all twenty real-time starts.
        self.assertGreater(counts["sent"], 0)
        self.assertLessEqual(counts["sent"], counts["scheduled"])
        self.assertEqual(counts["sent"] + counts["unsent"], counts["scheduled"])
        self.assertEqual(counts["input_acknowledged"], counts["sent"])
        self.assertEqual(counts["completed"], counts["sent"], counts)
        self.assertEqual(counts["enqueue_failed"], 0)
        self.assertEqual(counts["producer_errors"], 0)
        self.assertEqual(report["missing_acknowledged_ids"], [])
        # This is a functional transport test, not a scheduler capacity test.
        # The prospective 10 ms source-fidelity gate is evaluated in pure tests
        # with controlled clocks and may legitimately fail on a shared CI host.
        self.assertTrue(report["delivery_accounting_valid"], report["audit_errors"])
        self.assertIn("arrival_fidelity", report)
        self.assertTrue(report["experiment"]["source_tree_unchanged"])
        self.assertEqual("prepared", report["experiment"]["requested"]["source_encoding_mode"])
        self.assertEqual("prepared", report["config"]["source_encoding_mode"])
        self.assertGreater(report["source_encoding"]["prepared_rows"], 0)
        self.assertEqual("process", report["experiment"]["requested"]["resource_monitor_mode"])
        observer_pid = report["experiment"]["resource_monitor"]["pid"]
        self.assertNotEqual(observer_pid, os.getpid())
        worker = report["experiment"]["workers"][0]
        samples = [
            json.loads(line)
            for line in (root / "experiment" / "resources.jsonl").read_text().splitlines()
        ]
        self.assertTrue(
            any(
                sample["workers"][0]["pid"] == worker["pid"]
                for sample in samples
                if "workers" in sample
            )
        )
        self.assertTrue(
            any(sample.get("observer", {}).get("pid") == observer_pid for sample in samples)
        )
