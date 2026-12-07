"""CLI wiring tests keep actual transport tests separate and opt-in."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ctr_platform.cli import _parser, main
from ctr_platform.worker import BatchStats


class StreamingCliTests(unittest.TestCase):
    def test_capture_cli_forwards_profile_role_and_returns_failed_capture_status(self):
        for valid in (True, False):
            with (
                self.subTest(valid=valid),
                patch(
                    "ctr_platform.capture_benchmark.run_capture_benchmark",
                    return_value={"capture_valid": valid, "service_rate_evidence_valid": False},
                ) as run,
            ):
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    code = main(
                        [
                            "capture-benchmark",
                            "--templates",
                            "frames.json",
                            "--output",
                            "out",
                            "--audit-writer-mode",
                            "queued",
                            "--profile",
                            "--profile-role",
                            "actor",
                            "--capture-cpu-spans",
                        ]
                    )
                self.assertEqual(code, 0 if valid else 1)
                self.assertEqual(run.call_args.args, (Path("frames.json"), Path("out")))
                self.assertEqual(run.call_args.kwargs["profile_role"], "actor")
                self.assertTrue(run.call_args.kwargs["profile"])
                self.assertTrue(run.call_args.kwargs["capture_cpu_spans"])
                self.assertFalse(json.loads(stream.getvalue())["service_rate_evidence_valid"])

    def test_capture_component_cli_has_separate_physical_workload_controls(self):
        args = _parser().parse_args(
            [
                "capture-benchmark",
                "--templates",
                "frames.json",
                "--output",
                "out",
                "--rate",
                "2500",
                "--audit-writer-mode",
                "queued",
                "--audit-buffer-bytes",
                "1048576",
                "--profile",
                "--profile-role",
                "actor",
            ]
        )
        self.assertEqual(args.rate, 2500)
        self.assertEqual(args.audit_buffer_bytes, 1048576)
        self.assertTrue(args.profile)
        self.assertEqual(args.profile_role, "actor")

    def invoke(self, args):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            self.assertEqual(main(args), 0)
        return json.loads(stream.getvalue())

    def test_http_server_access_logging_is_an_explicit_unchanged_control(self):
        for extra, expected in (([], True), (["--no-access-log"], False)):
            with (
                patch("uvicorn.run") as run,
                patch("ctr_platform.api.create_app", return_value="app"),
            ):
                self.assertEqual(main(["serve", "--bundle", "bundle", *extra]), 0)
            self.assertEqual(run.call_args.kwargs["access_log"], expected)

    def test_provisioning_uses_named_topics_and_declared_partitions(self):
        with patch("ctr_platform.kafka.create_topics") as provision:
            result = self.invoke(["kafka-init", "--topic-prefix", "cli-case", "--partitions", "4"])
        self.assertEqual(result["partitions"], 4)
        self.assertEqual(provision.call_args.kwargs["partitions"], 4)
        self.assertEqual(provision.call_args.args[1].input, "cli-case.requests")

    def test_worker_passes_shared_topic_group_and_lifecycle_controls(self):
        with patch("ctr_platform.worker.run_worker", return_value=BatchStats(3, 3)) as worker:
            response = self.invoke(
                [
                    "worker",
                    "--topic-prefix",
                    "cli-case",
                    "--bundle",
                    "bundle",
                    "--group-id",
                    "group",
                    "--batch-size",
                    "16",
                    "--max-records",
                    "3",
                    "--ready-file",
                    "ready",
                    "--stop-file",
                    "stop",
                    "--diagnostics-file",
                    "telemetry.jsonl",
                ]
            )
        self.assertEqual(response["scored"], 3)
        self.assertEqual(worker.call_args.args[1].batch_size, 16)
        self.assertEqual(worker.call_args.args[1].group_id, "group")
        self.assertEqual(worker.call_args.kwargs["stop_file"], Path("stop"))
        self.assertEqual(worker.call_args.kwargs["max_records"], 3)
        self.assertEqual(worker.call_args.kwargs["diagnostics_path"], Path("telemetry.jsonl"))

    def test_collector_reports_deliveries_not_unique_materialized_scores(self):
        with patch("ctr_platform.collector.run_collector", return_value=2) as collector:
            response = self.invoke(
                [
                    "collect",
                    "--topic-prefix",
                    "cli-case",
                    "--database",
                    "results.sqlite",
                    "--group-id",
                    "audit",
                    "--max-records",
                    "2",
                ]
            )
        self.assertEqual(response["processed_deliveries"], 2)
        self.assertEqual(collector.call_args.args[3], "cli-case.results")

    def test_experiment_parses_cpu_allocations_and_measurement_boundaries(self):
        result = {"claim_valid": True, "rates_per_second": {}, "latency_ms": {}}
        with patch("ctr_platform.experiment.run_experiment", return_value=result) as run:
            self.invoke(
                [
                    "experiment",
                    "--bundle",
                    "bundle",
                    "--data",
                    "data.jsonl",
                    "--output",
                    "out",
                    "--workers",
                    "4",
                    "--worker-cpu-ids",
                    "0,2,4,6",
                    "--source-cpu-ids",
                    "8,10",
                    "--measure-seconds",
                    "20",
                    "--rate",
                    "2500",
                    "--audit-writer-mode",
                    "queued",
                    "--audit-buffer-bytes",
                    "1048576",
                ]
            )
        self.assertEqual(run.call_args.kwargs["worker_cpu_ids"], [0, 2, 4, 6])
        self.assertEqual(run.call_args.kwargs["source_cpu_ids"], [8, 10])
        self.assertEqual(run.call_args.kwargs["measure_seconds"], 20)
        self.assertEqual(run.call_args.kwargs["rate"], 2500)
        self.assertEqual(run.call_args.kwargs["audit_writer_mode"], "queued")
        self.assertEqual(run.call_args.kwargs["audit_buffer_bytes"], 1048576)

    def test_invalid_names_fail_before_broker_provisioning(self):
        with (
            patch("ctr_platform.kafka.create_topics") as provision,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(main(["kafka-init", "--topic-prefix", "unsafe/topic"]), 2)
            provision.assert_not_called()

    def test_study_execution_failure_returns_nonzero_without_hiding_status(self):
        status = {"scheduled": 2, "failed": 1, "incomplete": 0, "all_evidence_valid": False}
        stream = io.StringIO()
        with (
            patch("ctr_platform.study.run_study", return_value=status),
            contextlib.redirect_stdout(stream),
        ):
            code = main(["study", "--config", "study.json", "--output", "study-output"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(stream.getvalue()), status)

    def test_acquisition_uses_explicit_sample_budget_and_reports_canonical_path(self):
        with patch(
            "ctr_platform.acquire.acquire_criteo", return_value=Path("sample/records.jsonl")
        ) as acquire:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(
                    main(["acquire", "--output", "sample", "--rows-per-day", "200"]), 0
                )
        acquire.assert_called_once_with(Path("sample"), 200)
        self.assertEqual(Path(output.getvalue().strip()), Path("sample/records.jsonl"))

    def test_manifest_sampling_passes_the_pinned_manifest_and_explicit_byte_budget(self):
        with patch(
            "ctr_platform.sampling.sample_manifest", return_value=Path("sample/records.jsonl")
        ) as sample:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(
                    main(
                        [
                            "sample",
                            "--manifest",
                            "plan.json",
                            "--output",
                            "sample",
                            "--max-source-bytes",
                            "1000",
                        ]
                    ),
                    0,
                )
        sample.assert_called_once_with(Path("plan.json"), Path("sample"), max_source_bytes=1000)
        self.assertEqual(Path(output.getvalue().strip()), Path("sample/records.jsonl"))

    def test_prediction_file_shape_is_rejected_before_any_inference(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "invalid-features.json"
            with patch("ctr_platform.model.load_bundle") as load:
                for invalid in ({"features": []}, ["not-a-feature-object"]):
                    path.write_text(json.dumps(invalid), encoding="utf-8")
                    with self.subTest(invalid=invalid), contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(
                            main(["predict", "--bundle", "bundle", "--input", str(path)]), 2
                        )
                load.return_value.predict.assert_not_called()
