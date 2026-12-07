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
                    ]
                )
            self.assertEqual(0, code)
            self.assertEqual(broker, run.call_args.kwargs["broker_environment_path"])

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
