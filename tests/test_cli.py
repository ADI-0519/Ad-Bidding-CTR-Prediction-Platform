import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ctr_platform.cli import main
from ctr_platform.model import load_bundle
from tests.support import write_fixture


class WorkflowTests(unittest.TestCase):
    def test_clock_doctor_forwards_limits_and_does_not_return_success_for_failed_evidence(self):
        from unittest.mock import patch

        for status in ("anomalies_observed", "incomplete", "failed"):
            with (
                self.subTest(status=status),
                contextlib.redirect_stdout(io.StringIO()),
                patch(
                    "ctr_platform.clock_diagnostic.run_clock_diagnostic",
                    return_value={"status": status, "completed": False, "samples": 2},
                ) as run,
            ):
                code = main(
                    [
                        "clock-doctor",
                        "--output",
                        "clock.json",
                        "--duration-seconds",
                        "3",
                        "--sample-rate",
                        "4",
                        "--max-samples",
                        "12",
                        "--max-events",
                        "1",
                        "--offset-drop-threshold-ns",
                        "1000",
                    ]
                )
                self.assertEqual(1, code)
                run.assert_called_once_with(
                    Path("clock.json"),
                    duration_seconds=3.0,
                    sample_rate=4,
                    max_samples=12,
                    max_events=1,
                    offset_drop_threshold_ns=1000,
                )

    def test_clock_doctor_is_model_free_in_a_fresh_process(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            script = root / "clock_cli.py"
            script.write_text(
                "import builtins,sys\n"
                "original=builtins.__import__\n"
                "blocked={'numpy','scipy','sklearn','xgboost','confluent_kafka'}\n"
                "def checked(name,*args,**kwargs):\n"
                "    if name.split('.')[0] in blocked: raise AssertionError(name)\n"
                "    return original(name,*args,**kwargs)\n"
                "builtins.__import__=checked\n"
                "from unittest.mock import patch\n"
                "from ctr_platform.cli import main\n"
                "with patch('ctr_platform.clock_diagnostic.run_clock_diagnostic',"
                "return_value={'status':'no_anomalies_observed','completed':True,'samples':2,"
                "'clock_stability_certified':False}):\n"
                "    raise SystemExit(main(['clock-doctor','--output',sys.argv[1]]))\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, str(script), str(root / "clock.json")],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual("no_anomalies_observed", payload["status"])
            self.assertFalse(payload["clock_stability_certified"])

    def test_experiment_cli_passes_optional_broker_environment_path(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            broker = root / "broker.json"
            summary = {"claim_valid": True, "rates_per_second": {}, "latency_ms": {}}
            with (
                patch("ctr_platform.experiment.run_experiment", return_value=summary) as run,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = main(
                    [
                        "experiment",
                        "--data",
                        str(root / "data.jsonl"),
                        "--bundle",
                        str(root / "bundle"),
                        "--output",
                        str(root / "run"),
                        "--broker-environment",
                        str(broker),
                        "--source-encoding-mode",
                        "prepared",
                        "--resource-monitor-mode",
                        "process",
                        "--source-poll-tail-ns",
                        "500000",
                    ]
                )
            self.assertEqual(0, code)
            self.assertEqual(broker, run.call_args.kwargs["broker_environment_path"])
            self.assertEqual("prepared", run.call_args.kwargs["source_encoding_mode"])
            self.assertEqual("process", run.call_args.kwargs["resource_monitor_mode"])
            self.assertEqual(500000, run.call_args.kwargs["source_poll_tail_ns"])

    def test_actual_cli_audits_trains_and_scores_through_one_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset, splits = write_fixture(root)
            bundle = root / "bundle"
            command = [sys.executable, "-m", "ctr_platform"]
            completed = subprocess.run(
                command
                + [
                    "train",
                    "--data",
                    str(dataset),
                    "--splits",
                    str(splits),
                    "--output",
                    str(bundle),
                    "--rounds",
                    "8",
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(
                set(json.loads(completed.stdout)["test_log_loss"]),
                {"constant", "logistic_regression", "xgboost_raw", "xgboost"},
            )
            rows = [{"site": "news", "count": 2.0}, {"site": "unseen", "count": None}]
            input_path = root / "features.json"
            input_path.write_text(json.dumps(rows), encoding="utf-8")
            scored = subprocess.run(
                command + ["predict", "--bundle", str(bundle), "--input", str(input_path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(scored.returncode, 0, scored.stderr)
            response = json.loads(scored.stdout)
            offline = load_bundle(bundle)
            self.assertEqual(response["bundle_id"], offline.bundle_id)
            np.testing.assert_allclose(
                response["probabilities"], offline.predict(rows), rtol=0, atol=1e-7
            )

    def test_source_provenance_mismatch_fails_before_training(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset, splits = write_fixture(root)
            (root / "provenance.json").write_text(
                json.dumps({"canonical_sha256": "wrong"}), encoding="utf-8"
            )
            with contextlib.redirect_stderr(io.StringIO()):
                code = main(
                    [
                        "train",
                        "--data",
                        str(dataset),
                        "--splits",
                        str(splits),
                        "--output",
                        str(root / "bundle"),
                    ]
                )
            self.assertEqual(code, 2)
            self.assertFalse((root / "bundle").exists())

    def test_audit_does_not_overwrite_existing_results(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset, splits = write_fixture(root)
            args = [
                "audit",
                "--data",
                str(dataset),
                "--splits",
                str(splits),
                "--output",
                str(root / "audit.json"),
            ]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 0)
            original = (root / "audit.json").read_bytes()
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(args), 2)
            self.assertEqual((root / "audit.json").read_bytes(), original)

    def test_missing_files_and_bad_split_configuration_fail_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset, splits = write_fixture(root)
            for invalid in (root / "missing.json", splits):
                splits.write_text("{}", encoding="utf-8")
                with contextlib.redirect_stderr(io.StringIO()):
                    code = main(
                        [
                            "audit",
                            "--data",
                            str(dataset),
                            "--splits",
                            str(invalid),
                            "--output",
                            str(root / "audit.json"),
                        ]
                    )
                self.assertEqual(code, 2)
