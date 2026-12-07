"""Native launch control/provenance only; no benchmark or Docker is exercised."""

import io
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from ctr_platform.native_study import launch_native_study, main


class Process:
    def __init__(self, available=tuple(range(8)), fail_restore=False):
        self.original = list(available)
        self.affinity = list(available)
        self.set_calls = []
        self.fail_restore = fail_restore

    def cpu_affinity(self, values=None):
        if values is None:
            return list(self.affinity)
        self.set_calls.append(list(values))
        if self.fail_restore and len(self.set_calls) > 1 and list(values) == self.original:
            raise OSError("controlled restore failure")
        self.affinity = list(values)


class NativeStudyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        # Hosted Windows runners may return an 8.3 TEMP alias. Compare the same
        # canonical location the launcher uses, not two spellings of one path.
        self.root = Path(self.temporary.name).resolve()
        (self.root / "data.jsonl").write_text("fixture")
        (self.root / "bundle").mkdir()
        self.config = {
            "data": str(self.root / "data.jsonl"),
            "bundle_path": str(self.root / "bundle"),
            "bootstrap_servers": "127.0.0.1:9094",
            "source_cpu_ids": [0, 2],
            "worker_cpu_ids": [4, 6],
            "repeats": 1,
            "common": {
                "warmup_seconds": 0,
                "measure_seconds": 1,
                "drain_seconds": 1,
                "ttl_ms": 250,
                "max_records": 1000,
            },
            "cases": [{"case_id": "one", "workers": 1, "batch_size": 64, "rate": 100}],
        }
        self.broker = {
            "bootstrap_servers": "127.0.0.1:9094",
            "image_digest": "apache/kafka@sha256:" + "a" * 64,
            "compose_configuration": {"services": {"kafka": {"image": "captured"}}},
            "resources": {
                "broker": {
                    "kind": "cgroup_v2",
                    "cpuset_cpus": "0-7",
                    "cpu_max": "200000 100000",
                    "memory_max": "2147483648",
                }
            },
            "inspect": {"captured_container_id": "retained"},
        }
        self.runtime = {
            "platform": "Windows-observed",
            "processor": "observed processor",
            "logical_cpus": 8,
            "physical_cpus_reported": 4,
            "ram_bytes": 16_000_000_000,
            "python": "fixture runtime",
        }
        self.config_path, self.broker_path = self.root / "config.json", self.root / "broker.json"
        self.output = self.root / "launch"
        self.save()

    def save(self):
        self.config_path.write_text(json.dumps(self.config))
        self.broker_path.write_text(json.dumps(self.broker))

    def run_launch(self, process, side_effect=None):
        with ExitStack() as stack:
            stack.enter_context(patch("psutil.Process", return_value=process))
            stack.enter_context(
                patch("ctr_platform.experiment._runtime", return_value=self.runtime)
            )
            harness = stack.enter_context(
                patch(
                    "ctr_platform.study.run_study",
                    side_effect=side_effect,
                    return_value={"all_evidence_valid": False, "scheduled": 1},
                )
            )
            status = launch_native_study(self.config_path, self.broker_path, self.output)
            return status, harness

    def test_one_existing_harness_run_with_immutable_inputs_truthful_ledger_and_restoration(self):
        original_config, original_broker = (
            self.config_path.read_bytes(),
            self.broker_path.read_bytes(),
        )
        process = Process()

        def inspect_launch(config_path, output):
            effective = json.loads(config_path.read_bytes())
            self.assertEqual(output, self.output / "study")
            self.assertEqual(process.affinity, [0, 2, 4, 6])
            ledger_path = Path(effective.pop("broker_environment_path"))
            self.assertEqual(effective, self.config)
            ledger = json.loads(ledger_path.read_bytes())
            self.assertEqual(ledger["format_version"], 2)
            self.assertEqual(ledger["resources"]["broker"], self.broker["resources"]["broker"])
            self.assertEqual(ledger["inspect"], self.broker["inspect"])
            runner = ledger["resources"]["runner"]
            self.assertEqual(runner["source_cpu_ids"], [0, 2])
            self.assertEqual(runner["worker_cpu_ids"], [4, 6])
            self.assertIsNone(runner["cpu_max"])
            self.assertIsNone(runner["memory_max"])
            self.assertEqual(runner["limits_status"], "unverified")
            self.assertEqual(runner["host"]["ram_bytes"], self.runtime["ram_bytes"])
            self.assertEqual(os.environ["OMP_NUM_THREADS"], "1")
            return {"all_evidence_valid": False, "scheduled": 1}

        with patch.dict(os.environ, {"OMP_NUM_THREADS": "7"}):
            status, harness = self.run_launch(process, inspect_launch)
            self.assertEqual(os.environ["OMP_NUM_THREADS"], "7")
        self.assertFalse(status["all_evidence_valid"])
        harness.assert_called_once()
        self.assertEqual(process.set_calls, [[0, 2, 4, 6], list(range(8))])
        self.assertEqual(self.config_path.read_bytes(), original_config)
        self.assertEqual(self.broker_path.read_bytes(), original_broker)
        start = json.loads((self.output / "launch-start.json").read_bytes())
        final = json.loads((self.output / "launch-complete.json").read_bytes())
        self.assertEqual(start["original_affinity"], list(range(8)))
        self.assertTrue(final["affinity_restored"])
        self.assertEqual(len(start["original_config_sha256"]), 64)
        self.assertEqual(len(start["broker_capture_sha256"]), 64)

    def test_invalid_missing_or_outside_allowance_controls_fail_before_output_or_pin(self):
        for field, value in (
            ("source_cpu_ids", None),
            ("source_cpu_ids", [8]),
            ("worker_cpu_ids", [True]),
            ("worker_cpu_ids", [4, 4]),
            ("broker_environment_path", str(self.broker_path)),
            ("cases", [{"case_id": "one", "workers": True, "batch_size": 64, "rate": 100}]),
        ):
            with self.subTest(field=field, value=value):
                original = self.config
                self.config = {**original, field: value}
                self.save()
                process = Process()
                with self.assertRaises(ValueError):
                    self.run_launch(process)
                self.assertEqual(process.set_calls, [])
                self.assertFalse(self.output.exists())
                self.config = original
        self.save()
        self.broker["image_digest"] = "unverified:latest"
        self.save()
        process = Process()
        with self.assertRaises(ValueError):
            self.run_launch(process)
        self.assertEqual(process.set_calls, [])
        self.assertFalse(self.output.exists())

    def test_existing_output_is_never_replaced(self):
        self.output.mkdir()
        marker = self.output / "retained.txt"
        marker.write_text("keep")
        process = Process()
        with self.assertRaises(FileExistsError):
            self.run_launch(process)
        self.assertEqual(marker.read_text(), "keep")
        self.assertEqual(process.set_calls, [])

    def test_strict_bounded_object_inputs_and_prepopulated_runner_fail_before_output(self):
        config_bytes, broker_bytes = self.config_path.read_bytes(), self.broker_path.read_bytes()
        populated = json.loads(broker_bytes)
        populated["resources"]["runner"] = None
        for target, raw in (
            (self.config_path, b"[]"),
            (self.broker_path, b"[]"),
            (self.broker_path, b"{broken"),
            (self.config_path, b'{"duplicate":1,"duplicate":2,' + config_bytes[1:]),
            (self.broker_path, b'{"duplicate":1,"duplicate":2,' + broker_bytes[1:]),
            (self.broker_path, b" " * 4_194_305),
            (self.broker_path, json.dumps(populated).encode()),
        ):
            with self.subTest(target=target.name, bytes=len(raw)):
                self.config_path.write_bytes(config_bytes)
                self.broker_path.write_bytes(broker_bytes)
                target.write_bytes(raw)
                process = Process()
                with self.assertRaises(ValueError):
                    self.run_launch(process)
                self.assertFalse(self.output.exists())
                self.assertEqual(process.set_calls, [])

    def test_cli_forwards_paths_once_and_does_not_turn_completion_into_a_pass(self):
        output = io.StringIO()
        with (
            patch(
                "ctr_platform.native_study.launch_native_study",
                return_value={"all_evidence_valid": False},
            ) as launch,
            patch("sys.stdout", output),
        ):
            result = main(
                [
                    "--config",
                    str(self.config_path),
                    "--broker-capture",
                    str(self.broker_path),
                    "--output",
                    str(self.output),
                ]
            )
        self.assertEqual(result, 0)
        launch.assert_called_once_with(self.config_path, self.broker_path, self.output)
        self.assertEqual(
            json.loads(output.getvalue()), {"study_completed": True, "all_evidence_valid": False}
        )

    def test_failure_restores_and_restore_failure_never_masks_same_fatal_primary(self):
        for restore_failure in (False, True):
            with self.subTest(restore_failure=restore_failure):
                self.output = self.root / f"failure-{restore_failure}"
                primary = type("OriginalFatal", (BaseException,), {})("controlled fatal")
                process = Process(fail_restore=restore_failure)
                with self.assertRaises(BaseException) as captured:
                    self.run_launch(process, primary)
                self.assertIs(captured.exception, primary)
                self.assertEqual(process.set_calls, [[0, 2, 4, 6], list(range(8))])
                final = json.loads((self.output / "launch-complete.json").read_bytes())
                self.assertEqual(final["affinity_restored"], not restore_failure)
                if restore_failure:
                    self.assertTrue(primary.__notes__)

    def test_successful_harness_cannot_hide_failed_affinity_restoration(self):
        with self.assertRaises(OSError):
            self.run_launch(Process(fail_restore=True))
        final = json.loads((self.output / "launch-complete.json").read_bytes())
        self.assertFalse(final["affinity_restored"])


if __name__ == "__main__":
    unittest.main()
