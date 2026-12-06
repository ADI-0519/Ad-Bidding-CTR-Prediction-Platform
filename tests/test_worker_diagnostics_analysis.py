"""Actual Node CLI acceptance; synthetic stage timings are not performance evidence."""

import hashlib
import json
import shutil
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

NODE = shutil.which("node")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze-worker-diagnostics.mjs"


@unittest.skipUnless(NODE, "Node.js is required for independent stage analysis")
class WorkerDiagnosticsAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.experiment = self.root / "archived-experiment"
        self.experiment.mkdir()
        self.output = self.root / "report.json"
        self.telemetry = self.experiment / "worker-0-telemetry.jsonl"
        self.summary = {
            "bundle_id": "bundle",
            "source_sha256": "data",
            "measurement_clock": {
                "measure_start_monotonic_ns": 1_000_000_000,
                "measure_end_monotonic_ns": 2_000_000_000,
            },
            "experiment": {
                "source_tree": {"sha256": "source"},
                "workers": [
                    {"pid": 123, "diagnostics_file": "Z:\\old-machine\\worker-0-telemetry.jsonl"},
                ],
            },
        }

        def span(start, duration):
            return {
                "count": 1,
                "first_start_ns": start,
                "last_end_ns": start + duration,
                "total_ns": duration,
            }

        self.batch = {
            "kind": "worker_batch",
            "pid": 123,
            "bundle_id": "bundle",
            "status": "committed",
            "consumed_count": 2,
            "outcomes": {"scored": 2},
            "consume_start_ns": 1_100_000_000,
            "consume_return_ns": 1_105_000_000,
            "consume_duration_ns": 5_000_000,
            "stages": {
                "validation": span(1_105_000_000, 20_000),
                "result_encoding": span(1_105_300_000, 10_000),
                "enqueue": span(1_105_500_000, 5000),
                "delivery_poll": span(1_105_700_000, 1000),
                "flush": span(1_106_000_000, 1_000_000),
                "commit": span(1_109_000_000, 1_000_000),
            },
            "prediction": {
                "transform_total_ns": 100_000,
                "model_call_total_ns": 50_000,
                "postprocess_total_ns": 10_000,
            },
        }
        self.rows = [deepcopy(self.batch)]
        for stamp in (1_200_000_000, 1_800_000_000):
            for role in ("producer", "consumer"):
                self.rows.append(
                    {
                        "kind": "native_stats",
                        "pid": 123,
                        "bundle_id": "bundle",
                        "client_role": role,
                        "callback_observed_ns": stamp,
                        "client": {"replyq": 0, "msg_cnt": 0, "msg_size": 0},
                        "partition_totals": {"fetchq_cnt": 0},
                        "brokers": {
                            "broker": {
                                "rtt": {"cnt": 1, "avg": 10, "p99": 15, "max": 20},
                                "req_timeouts": 0,
                                "txerrs": 0,
                                "txretries": 0,
                                "rxerrs": 0,
                                "disconnects": 0,
                            }
                        },
                    }
                )

    def run_cli(self, *extra):
        (self.experiment / "experiment.json").write_text(json.dumps(self.summary), encoding="utf-8")
        self.telemetry.write_text(
            "".join(json.dumps(row) + "\n" for row in self.rows), encoding="utf-8"
        )
        return subprocess.run(
            [
                NODE,
                str(SCRIPT),
                "--experiment",
                str(self.experiment),
                "--output",
                str(self.output),
                *extra,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    def test_cli_uses_selected_experiment_and_local_archived_telemetry(self):
        completed = self.run_cli()
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["selected"]["full_batches"], 1)
        self.assertEqual(report["selected"]["consumed"], 2)
        self.assertEqual(report["stage_ms_unweighted_batches"]["consume"]["p50"], 5)
        self.assertEqual(report["stage_ms_unweighted_batches"]["model_wrapper"]["p50"], 0.05)
        self.assertEqual(
            report["provenance"]["analysis_script_sha256"],
            hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
        )
        self.assertEqual(
            report["provenance"]["worker_telemetry_files"][0]["sha256"],
            hashlib.sha256(self.telemetry.read_bytes()).hexdigest(),
        )

    def test_malformed_and_unsafe_timing_fail_without_output(self):
        original = deepcopy(self.batch)
        for field, value in (
            ("consume_duration_ns", -1),
            ("consume_start_ns", 2**53 + 2),
            ("consume_return_ns", 1_090_000_000),
        ):
            with self.subTest(field=field):
                self.rows[0] = deepcopy(original) | {field: value}
                completed = self.run_cli()
                self.assertNotEqual(completed.returncode, 0)
                self.assertFalse(self.output.exists())

    def test_empty_window_uses_null_statistics_and_unavailable_native_deltas(self):
        self.summary["measurement_clock"] = {
            "measure_start_monotonic_ns": 3_000_000_000,
            "measure_end_monotonic_ns": 4_000_000_000,
        }
        completed = self.run_cli()
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["selected"]["full_batches"], 0)
        self.assertIsNone(report["stage_ms_unweighted_batches"]["consume"]["mean"])
        self.assertIsNone(report["native"]["producer"]["cumulative_counter_deltas"]["req_timeouts"])
        self.assertFalse(report["native"]["producer"]["counter_deltas_available"])

    def test_output_is_not_overwritten(self):
        self.output.write_text("retain earlier report", encoding="utf-8")
        completed = self.run_cli()
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(self.output.read_text(), "retain earlier report")

    def test_paths_are_required_instead_of_using_one_hardcoded_run(self):
        completed = subprocess.run(
            [NODE, str(SCRIPT)], capture_output=True, text=True, timeout=15, check=False
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
