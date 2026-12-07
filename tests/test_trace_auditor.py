"""Independent Node auditor acceptance; synthetic traces are not load evidence."""

import base64
import json
import shutil
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

NODE = shutil.which("node")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit-trace.mjs"


@unittest.skipUnless(NODE, "Node.js is required for the independent trace auditor")
class TraceAuditorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.trace = self.root / "trace.jsonl"
        self.summary_path = self.root / "experiment.json"
        self.summary = {
            "run_id": "run",
            "bundle_id": "bundle",
            "claim_valid": False,
            "config": {"rate": 2, "warmup_seconds": 0.5, "measure_seconds": 1, "ttl_ms": 100},
            "measurement_clock": {
                "measure_start_monotonic_ns": 1_000_000_000,
                "measure_end_monotonic_ns": 2_000_000_000,
            },
            "counts": {
                "scheduled": 2,
                "attempted": 2,
                "sent": 2,
                "input_acknowledged": 2,
                "unsent": 0,
                "enqueue_failed": 0,
                "producer_errors": 0,
                "completed": 1,
                "timely": 1,
                "goodput_completions": 1,
                "window_completions": 1,
                "expired": 1,
                "invalid": 0,
                "duplicate_scores": 0,
                "mixed_outcomes": 0,
                "foreign_results": 0,
            },
            "latency_ms": {"p50": 50, "p95": 50, "p99": 50},
            "rates_per_second": {
                "scheduled": 2,
                "attempted": 2,
                "sent": 2,
                "input_acknowledged_cohort": 2,
                "completed_in_window": 1,
                "deadline_valid_goodput": 1,
            },
            "service_deadline_success": 0.5,
            "workload_fulfillment": 0.5,
            "missing_acknowledged_ids": [],
            "unknown_ack_ids": [],
        }
        self.rows = [
            self.result("scored", "scored", 1_060_000_000),
            self.ack("expired", 1_520_000_000),
            self.source("warm", "warmup", 600_000_000),
            self.result("warm", "scored", 650_000_000),
            self.source("scored", "measure", 1_010_000_000),
            self.ack("warm", 620_000_000),
            self.result("expired", "expired", 1_700_000_000),
            self.source("expired", "measure", 1_500_000_000),
            self.ack("scored", 1_020_000_000),
            {"kind": "gc_pause", "generation": 2, "duration_ns": 123},
        ]

    def source(self, event_id, phase, sent):
        return {
            "kind": "source",
            "event_id": event_id,
            "source_id": "dataset-row",
            "phase": phase,
            "scheduled_monotonic_ns": sent,
            "attempted_monotonic_ns": sent,
            "sent_monotonic_ns": sent,
            "emitted_at_ns": 9_000_000_000_000_000_000,
            "enqueue_error": None,
        }

    def ack(self, event_id, stamp):
        return {
            "kind": "input_ack",
            "event_id": event_id,
            "acked_monotonic_ns": stamp,
            "error": None,
        }

    def result(self, event_id, status, stamp, *, bundle="bundle"):
        payload = {
            "schema_version": 1,
            "run_id": "run",
            "event_id": event_id,
            "bundle_id": bundle,
            "ttl_ns": 100_000_000,
            "emitted_at_ns": 9_000_000_000_000_000_000,
            "status": status,
            "probability": 0.2 if status == "scored" else None,
            "reason": None if status == "scored" else "deadline",
            "source": {"topic": "requests", "partition": 0, "offset": 0},
            "timings": {
                "received_at_ns": 9_000_000_000_000_000_000,
                "completed_at_ns": 9_000_000_000_000_000_000,
                "scoring_ns": 1000,
                "batch_size": 1,
            },
        }
        return {
            "kind": "result",
            "observed_monotonic_ns": stamp,
            "observed_epoch_ns": 9_000_000_000_000_000_000,
            "payload_b64": base64.b64encode(json.dumps(payload).encode()).decode(),
        }

    def run_auditor(self, *, extra=()):
        self.trace.write_text(
            "".join(json.dumps(row) + "\n" for row in self.rows), encoding="utf-8"
        )
        self.summary_path.write_text(json.dumps(self.summary), encoding="utf-8")
        completed = subprocess.run(
            [
                NODE,
                str(SCRIPT),
                "--trace",
                str(self.trace),
                "--summary",
                str(self.summary_path),
                *extra,
            ],
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
        return completed

    def test_out_of_order_trace_recounts_without_treating_monitor_failure_as_count_mismatch(self):
        completed = self.run_auditor()
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        report = json.loads(completed.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["actual"]["counts"]["completed"], 1)
        self.assertEqual(report["actual"]["counts"]["expired"], 1)
        self.assertEqual(report["actual"]["latency_ms"]["p99"], 50)
        self.assertIn("epoch", report["scope"])

    def test_altered_python_summary_is_not_accepted_as_trace_truth(self):
        self.summary["counts"]["completed"] = 123
        completed = self.run_auditor()
        self.assertNotEqual(completed.returncode, 0)
        report = json.loads(completed.stdout)
        self.assertEqual(report["actual"]["counts"]["completed"], 1)
        self.assertTrue(report["mismatches"])

    def test_duplicate_source_and_scored_output_are_not_extra_unique_work(self):
        self.rows.append(deepcopy(self.rows[0]))
        self.rows.append(deepcopy(self.rows[4]))
        completed = self.run_auditor()
        self.assertNotEqual(completed.returncode, 0)
        report = json.loads(completed.stdout)
        self.assertEqual(report["actual"]["counts"]["completed"], 1)
        self.assertEqual(report["actual"]["counts"]["duplicate_scores"], 1)
        self.assertTrue(report["errors"])

    def test_unknown_ids_wrong_bundle_and_unsafe_monotonic_values_fail(self):
        original = deepcopy(self.rows)
        for addition in (
            self.result("unknown", "scored", 1_070_000_000),
            self.result("scored", "scored", 1_070_000_000, bundle="other"),
            self.source("unsafe", "measure", 2**53 + 2),
        ):
            with self.subTest(addition=addition):
                self.rows = original + [addition]
                completed = self.run_auditor()
                self.assertNotEqual(completed.returncode, 0)
                report = json.loads(completed.stdout)
                self.assertTrue(report["errors"])

    def test_identity_bound_fails_without_silent_sampling(self):
        completed = self.run_auditor(extra=("--max-events", "2"))
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("bound", json.loads(completed.stdout)["errors"][0])


if __name__ == "__main__":
    unittest.main()
