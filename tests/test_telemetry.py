"""Bounded diagnostic records are optional evidence, not throughput tests."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ctr_platform.telemetry import PredictionTiming, WorkerDiagnostics


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "stages.jsonl"

    def test_one_record_per_batch_with_exact_grouping_and_overlapping_callback_observations(self):
        with WorkerDiagnostics(self.path, pid=123, bundle_id="bundle") as writer:
            with writer.batch(3, 100, 120) as batch:
                batch.add_span("validation", 120, 130)
                batch.record_prediction(PredictionTiming(3, 130, 150, 150, 170, 180))
                batch.add_span("result_encoding", 180, 190)
                batch.observe_delivery(None, observed_ns=195)
                batch.observe_delivery("rejected", observed_ns=205)
                batch.add_span("enqueue", 190, 210)
                batch.add_span("flush", 210, 220)
                batch.add_span("commit", 220, 230)
                batch.set_outcomes({"consumed": 3, "scored": 3})
            with writer.batch(1, 240, 250):
                pass
        rows = [json.loads(line) for line in self.path.read_text().splitlines()]
        self.assertEqual(len(rows), 2)
        first, second = rows
        self.assertEqual((first["batch_id"], second["batch_id"]), ("123:1", "123:2"))
        self.assertEqual(first["consumed_count"], 3)
        self.assertEqual(first["prediction"]["call_count"], 1)
        self.assertEqual(first["prediction"]["row_count"], 3)
        self.assertEqual(first["prediction"]["transform_total_ns"], 20)
        self.assertEqual(first["prediction"]["model_call_total_ns"], 20)
        self.assertEqual(first["prediction"]["postprocess_total_ns"], 10)
        self.assertEqual(first["delivery_callbacks"]["count"], 2)
        self.assertEqual(first["delivery_callbacks"]["error_count"], 1)
        self.assertEqual(first["delivery_callbacks"]["first_observed_ns"], 195)
        self.assertEqual(first["delivery_callbacks"]["last_observed_ns"], 205)
        self.assertEqual(first["stages"]["enqueue"]["total_ns"], 20)

    def test_native_snapshot_is_allowlisted_bounded_and_clock_units_are_explicit(self):
        broker = {
            "state": "UP",
            "outbuf_cnt": 2,
            "req_timeouts": 1,
            "rtt": {"avg": 10, "p99": 20, "raw_histogram": [1, 2, 3]},
            "credential": "must_not_be_logged",
        }
        payload = {
            "name": "client",
            "type": "consumer",
            "ts": 123,
            "replyq": 3,
            "private": "must_not_be_logged",
            "brokers": {f"broker-{index}": broker for index in range(33)},
            "topics": {"input": {"partitions": {"0": {"fetchq_cnt": 4, "fetchq_size": 100}}}},
        }
        with WorkerDiagnostics(self.path, pid=123) as writer:
            writer.stats_callback("consumer")(json.dumps(payload))
        row = json.loads(self.path.read_text())
        self.assertEqual(row["kind"], "native_stats")
        self.assertEqual(row["client_role"], "consumer")
        self.assertEqual(row["native_snapshot_monotonic_us"], 123)
        self.assertEqual(len(row["brokers"]), 32)
        self.assertEqual(row["brokers_omitted"], 1)
        self.assertEqual(row["partition_totals"]["fetchq_cnt"], 4)
        self.assertNotIn("must_not_be_logged", self.path.read_text())
        self.assertNotIn("raw_histogram", self.path.read_text())

    def test_exclusive_path_and_failure_record_do_not_hide_original_exception(self):
        with WorkerDiagnostics(self.path) as writer:
            with self.assertRaisesRegex(RuntimeError, "controlled prediction failure"):
                with writer.batch(1, 100, 110):
                    raise RuntimeError("controlled prediction failure")
        row = json.loads(self.path.read_text())
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["error_type"], "RuntimeError")
        with self.assertRaises(FileExistsError):
            WorkerDiagnostics(self.path)

    def test_native_nonfinite_and_record_size_fail_visibly(self):
        with WorkerDiagnostics(self.path, max_record_bytes=512) as writer:
            for payload in (
                '{"replyq": NaN}',
                "{}",
                '{"name":"client","type":"producer","ts":123}',
            ):
                with self.subTest(payload=payload), self.assertRaises(ValueError):
                    writer.stats_callback("consumer")(payload)
            with self.assertRaisesRegex(ValueError, "record.*bound|bound.*record"):
                with writer.batch(1024, 100, 110) as batch:
                    batch.set_outcomes({"detail": "x" * 1024})

    def test_diagnostic_write_failure_is_not_suppressed(self):
        class BrokenStream:
            def write(self, _value):
                raise OSError("controlled diagnostic disk full")

            def flush(self):
                pass

            def close(self):
                pass

        with patch("ctr_platform.telemetry.Path.open", return_value=BrokenStream()):
            with self.assertRaisesRegex(OSError, "disk full"):
                with WorkerDiagnostics(self.path) as writer:
                    with writer.batch(1, 100, 110):
                        pass

    def test_malformed_or_oversized_native_frames_cannot_be_counted_as_coverage(self):
        core = {"name": "client", "type": "consumer", "ts": 123}
        malformed = [
            [],
            core | {"ts": True},
            core | {"ts": -1},
            core | {"ts": "123"},
            core | {"brokers": []},
            core | {"brokers": {"broker": 123}},
            core | {"topics": []},
            core | {"topics": {"topic": 123}},
            core | {"topics": {"topic": {"partitions": []}}},
            core | {"topics": {"topic": {"partitions": {"0": 123}}}},
        ]
        with WorkerDiagnostics(self.path) as writer:
            callback = writer.stats_callback("consumer")
            for payload in malformed:
                with self.subTest(payload=payload), self.assertRaises(ValueError):
                    callback(json.dumps(payload))
            with self.assertRaisesRegex(ValueError, "input byte bound"):
                callback("x" * 1_048_577)
        self.assertEqual(self.path.read_bytes(), b"")

    def test_diagnostic_flush_and_close_failures_are_visible_to_the_caller(self):
        for operation in ("flush", "close"):
            with self.subTest(operation=operation):

                class BrokenStream:
                    def __init__(self, failing_operation):
                        self.closed = False
                        self.failing_operation = failing_operation

                    def write(self, value):
                        return len(value)

                    def flush(self):
                        if self.failing_operation == "flush":
                            raise OSError("controlled diagnostic flush failure")

                    def close(self):
                        self.closed = True
                        if self.failing_operation == "close":
                            raise OSError("controlled diagnostic close failure")

                stream = BrokenStream(operation)
                with patch("ctr_platform.telemetry.Path.open", return_value=stream):
                    with self.assertRaisesRegex(OSError, f"diagnostic {operation}"):
                        with WorkerDiagnostics(self.path) as writer:
                            with writer.batch(1, 100, 110):
                                pass
                self.assertTrue(stream.closed)

    def test_incoherent_clock_or_row_totals_fail_instead_of_emitting_plausible_metrics(self):
        for arguments in ((0, 10, 20, 20, 30, 40), (1, 20, 10, 20, 30, 40)):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                PredictionTiming(*arguments)
        with WorkerDiagnostics(self.path) as writer:
            with self.assertRaises(ValueError):
                writer.batch(1, 110, 100)
            with self.assertRaisesRegex(ValueError, "exceed"):
                with writer.batch(1, 100, 110) as batch:
                    batch.record_prediction(PredictionTiming(2, 110, 120, 120, 130, 140))
        row = json.loads(self.path.read_text())
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["prediction"]["row_count"], 0)
