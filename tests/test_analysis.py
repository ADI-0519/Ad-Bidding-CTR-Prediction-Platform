"""Study statistics use tiny synthetic summaries, never claimed performance."""

import importlib.util
import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from ctr_platform.analysis import analyze_study, render_study


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "study"
        self.root.mkdir()
        self.output = Path(self.temporary.name) / "report"
        self.plan = {
            "format_version": 1,
            "config": {
                "baseline_case": "baseline",
                "bootstrap_servers": "127.0.0.1:9094",
                "source_cpu_ids": [4, 6],
                "worker_cpu_ids": [0, 2],
                "broker_environment_sha256": "a" * 64,
                "common": {
                    "warmup_seconds": 1,
                    "measure_seconds": 3,
                    "drain_seconds": 1,
                    "ttl_ms": 250,
                    "max_records": 1000,
                },
                "cases": [
                    {"case_id": "baseline", "rate": 100, "workers": 1, "batch_size": 64},
                    {"case_id": "treatment", "rate": 100, "workers": 1, "batch_size": 64},
                ],
            },
            "schedule": [],
        }

    def add(self, case, repeat, goodput, *, valid=True, p99=10):
        relative = f"runs/{case}/repeat-{repeat:02d}"
        self.plan["schedule"].append(
            {"case_id": case, "repeat": repeat, "relative_output": relative}
        )
        if goodput is None:
            return
        run_dir = self.root / relative
        run_dir.mkdir(parents=True)
        planned_case = next(
            value for value in self.plan["config"]["cases"] if value["case_id"] == case
        )
        summary = {
            "claim_valid": valid,
            "bundle_id": "same-bundle",
            "source_sha256": "same-source",
            "rates_per_second": {"deadline_valid_goodput": goodput},
            "latency_ms": {"p99": p99},
            "service_deadline_success": 0.99,
            "measurement_clock": {
                "measure_start_monotonic_ns": 1_000_000_000,
                "measure_end_monotonic_ns": 4_000_000_000,
            },
            "experiment": {
                "partitions": 1,
                "workers": [{"pid": 42 + index} for index in range(planned_case["workers"])],
                "requested": {
                    **self.plan["config"]["common"],
                    **{
                        name: self.plan["config"][name]
                        for name in ("bootstrap_servers", "source_cpu_ids", "worker_cpu_ids")
                    },
                    "batch_wait_ms": 5,
                    "scoring_mode": "vectorized",
                    "source_encoding_mode": "per_record",
                    "resource_monitor_mode": "thread",
                    "source_poll_tail_ns": 0,
                    "audit_writer_mode": "shared",
                    "audit_buffer_bytes": 8192,
                    **{name: value for name, value in planned_case.items() if name != "case_id"},
                },
                "source_tree": {"sha256": "same-tree"},
                "runtime": {
                    "python": "3.12.7 synthetic fixture",
                    "platform": "Linux synthetic fixture",
                    "packages": {"numpy": "fixture", "xgboost": "fixture"},
                    "librdkafka": "fixture",
                    "executable": "/fixture/bin/python",
                },
                "broker_environment_sha256": "a" * 64,
            },
        }
        (run_dir / "experiment.json").write_text(json.dumps(summary), encoding="utf-8")
        samples = []
        for timestamp, lag, cpu, rss in (
            (500_000_000, 999, 0, 999),
            (1_000_000_000, 2, 1, 1000),
            (2_000_000_000, 4, 2, 2000),
            (3_000_000_000, 6, 3, 3000),
            (4_000_000_000, 999, 9, 9999),
        ):
            samples.append(
                {
                    "monotonic_ns": timestamp,
                    "lag_sample_complete": True,
                    "total_committed_lag": lag,
                    "partitions": [{"partition": 0, "lag": lag}],
                    "workers": [
                        {"pid": 42 + index, "cpu_seconds": cpu, "rss_bytes": rss}
                        for index in range(planned_case["workers"])
                    ],
                }
            )
        (run_dir / "resources.jsonl").write_text("".join(json.dumps(row) + "\n" for row in samples))

    def analyze(self):
        (self.root / "plan.json").write_text(json.dumps(self.plan), encoding="utf-8")
        return analyze_study(self.root, self.output)

    def set_worker_cores(self, case, repeat, cores):
        path = self.root / f"runs/{case}/repeat-{repeat:02d}/resources.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row in rows:
            for worker in row["workers"]:
                worker["cpu_seconds"] = 10 + row["monotonic_ns"] / 1e9 * cores / len(row["workers"])
            # These are deliberately unrelated process counters: never charge
            # them to the aggregate worker-only metric.
            row["source"] = {"pid": 100, "cpu_seconds": row["monotonic_ns"] / 1e6}
            row["observer"] = {"pid": 101, "cpu_seconds": row["monotonic_ns"] / 1e6}
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    def fail_saved_run(self, case="treatment", repeat=0):
        directory = self.root / f"runs/{case}/repeat-{repeat:02d}"
        normal = directory / "experiment.json"
        summary = json.loads(normal.read_text())
        metadata = summary.pop("experiment")
        summary["config"] = {
            name: metadata["requested"][name]
            for name in (
                "rate",
                "warmup_seconds",
                "measure_seconds",
                "drain_seconds",
                "ttl_ms",
                "max_records",
                "source_encoding_mode",
                "source_poll_tail_ns",
                "audit_writer_mode",
                "audit_buffer_bytes",
            )
        }
        summary["counts"] = {"completed": 30, "timely": 25, "expired": 4}
        summary["missing_acknowledged_ids"] = ["unresolved-1", "unresolved-2"]
        summary["unknown_ack_ids"] = []
        measurement = directory / "measurement/summary.json"
        measurement.parent.mkdir()
        measurement.write_text(json.dumps(summary), encoding="utf-8")
        failure = directory / "failure.json"
        failure.write_text(
            json.dumps(
                {"error": "cleanup failed: synthetic original reason", "experiment": metadata}
            ),
            encoding="utf-8",
        )
        normal.unlink()
        return measurement, failure

    def assert_artifact_seal(self, seal, path):
        self.assertEqual(seal["relative_path"], path.relative_to(self.root).as_posix())
        self.assertEqual(seal["byte_length"], path.stat().st_size)
        self.assertEqual(seal["sha256"], sha256(path.read_bytes()).hexdigest())

    def test_failed_saved_measurement_retains_descriptive_pairs_and_real_provenance(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110, p99=8)
        measurement, failure = self.fail_saved_run()
        before = {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in self.root.glob("runs/**/*")
            if path.is_file()
        }
        report = self.analyze()
        normal = report["cases"]["baseline"]["runs"][0]
        run = report["cases"]["treatment"]["runs"][0]
        self.assertEqual(normal["measurement_origin"], "experiment_summary")
        self.assertEqual(normal["metadata_origin"], "experiment_summary.experiment")
        self.assertFalse(normal["controller_failed"])
        self.assertTrue(normal["valid"])
        self.assert_artifact_seal(
            normal["artifact_seals"]["measurement"],
            self.root / "runs/baseline/repeat-00/experiment.json",
        )
        self.assertEqual(
            normal["experiment_sha256"], normal["artifact_seals"]["measurement"]["sha256"]
        )
        self.assertEqual(run["measurement_origin"], "failed_measurement_summary")
        self.assertEqual(run["metadata_origin"], "failure.experiment")
        self.assertEqual(run["audit_valid_origin"], "failed_measurement_summary.claim_valid")
        self.assertTrue(run["audit_valid"])
        self.assertTrue(run["controller_failed"])
        self.assertEqual(run["status"], "failed")
        self.assertFalse(run["valid"])
        self.assertEqual(run["goodput"], 110)
        self.assertEqual(run["p99_ms"], 8)
        self.assertEqual(run["deadline_success"], 0.99)
        self.assertEqual(run["source_tree_sha256"], "same-tree")
        self.assertEqual(run["score_support"]["late_scored"], 5)
        self.assertEqual(run["score_support"]["unresolved_acknowledged_count"], 2)
        self.assertNotIn("missing_acknowledged_ids", run["score_support"])
        self.assertEqual(run["resources"]["worker_cpu_core_seconds_per_elapsed_second"], 1)
        self.assertTrue(run["resources"]["cpu_eligible"])
        self.assertNotIn("experiment_sha256", run)
        self.assert_artifact_seal(run["artifact_seals"]["measurement"], measurement)
        self.assert_artifact_seal(run["artifact_seals"]["failure"], failure)
        self.assertEqual(run["failure_sha256"], run["artifact_seals"]["failure"]["sha256"])
        self.assertIn("failure.json", run["controller_failure_origin"])
        self.assertTrue(
            any("synthetic original reason" in reason for reason in run["failure_reasons"])
        )
        contrast = report["contrasts"]["treatment"]
        self.assertEqual(contrast["n"], 1)
        self.assertEqual(contrast["valid_pair_count"], 0)
        self.assertEqual(contrast["goodput_difference"]["mean"], 10)
        self.assertEqual(contrast["pairs"], contrast["metrics"]["goodput"]["pairs"])
        for metric in contrast["metrics"].values():
            self.assertEqual(metric["available_pair_count"], 1)
            self.assertEqual(metric["valid_pair_count"], 0)
        self.assertFalse(report["controller_evidence_complete"])
        self.assertFalse(report["evidence_complete"])
        self.assertIn("analysis.py", report["analyzer_provenance"])
        self.assertIn("study_design.py", report["analyzer_provenance"])
        for path, original in before.items():
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), original)

    def test_failed_partial_p99_is_metric_local_and_cpu_process_scopes_are_reused(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110, p99=None)
        self.add_process_cost_records("treatment", mode="thread")
        self.plan["config"]["cases"][0]["resource_monitor_mode"] = "thread"
        self.fail_saved_run()
        report = self.analyze()
        run = report["cases"]["treatment"]["runs"][0]
        costs = run["resources"]["process_costs"]
        self.assertEqual(costs["source"]["average_cores"], 1)
        self.assertTrue(costs["observer"]["included_in_source"])
        self.assertIsNone(costs["observer"]["average_cores"])
        metrics = report["contrasts"]["treatment"]["metrics"]
        for name in ("goodput", "worker_cpu_core_seconds_per_elapsed_second"):
            self.assertEqual(metrics[name]["available_pair_count"], 1)
            self.assertEqual(metrics[name]["valid_pair_count"], 0)
        self.assertEqual(metrics["p99_ms"]["missing_pair_repeats"], [0])
        self.assertIsNone(run["p99_ms"])
        self.assertFalse(run["valid"])

    def test_failed_without_saved_measurement_is_unknown_despite_resources(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        measurement, failure = self.fail_saved_run()
        measurement.unlink()
        report = self.analyze()
        run = report["cases"]["treatment"]["runs"][0]
        self.assertEqual(run["status"], "failed")
        self.assertTrue(run["controller_failed"])
        self.assertIsNone(run["measurement_origin"])
        for name in ("goodput", "p99_ms", "deadline_success", "score_support", "audit_valid"):
            self.assertIsNone(run[name])
        self.assertIsNone(run["resources"])
        self.assertNotIn("experiment_sha256", run)
        self.assert_artifact_seal(run["artifact_seals"]["failure"], failure)
        for metric in report["contrasts"]["treatment"]["metrics"].values():
            self.assertEqual(metric["available_pair_count"], 0)
            self.assertEqual(metric["missing_pair_repeats"], [0])
        self.assertEqual(report["cases"]["treatment"]["invalid_count"], 1)
        self.assertEqual(report["cases"]["treatment"]["incomplete_count"], 0)

    def test_orphan_measurement_remains_incomplete_and_planned(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        _, failure = self.fail_saved_run()
        failure.unlink()
        report = self.analyze()
        run = report["cases"]["treatment"]["runs"][0]
        self.assertEqual(run["status"], "incomplete")
        self.assertIsNone(run["measurement_origin"])
        self.assertFalse(run["controller_failed"])
        self.assertIsNone(run["goodput"])
        self.assertEqual(report["cases"]["treatment"]["planned_count"], 1)
        self.assertEqual(report["cases"]["treatment"]["incomplete_count"], 1)
        self.assertFalse(report["controller_evidence_complete"])

    def test_failed_untrusted_metadata_does_not_discard_independent_measurements(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        measurement, failure = self.fail_saved_run()
        original_summary = json.loads(measurement.read_text())
        original_failure = json.loads(failure.read_text())
        for corruption in (
            "metadata_not_object",
            "workers_missing",
            "clock_missing",
            "clock_not_object",
            "requested_conflict",
            "broker_changed",
            "malformed_failure",
        ):
            with self.subTest(corruption=corruption):
                summary = json.loads(json.dumps(original_summary))
                record = json.loads(json.dumps(original_failure))
                if corruption == "metadata_not_object":
                    record["experiment"] = []
                elif corruption == "workers_missing":
                    del record["experiment"]["workers"]
                elif corruption == "clock_missing":
                    del summary["measurement_clock"]
                elif corruption == "clock_not_object":
                    summary["measurement_clock"] = []
                elif corruption == "requested_conflict":
                    record["experiment"]["requested"]["rate"] = 101
                elif corruption == "broker_changed":
                    record["experiment"]["broker_environment_sha256"] = "b" * 64
                measurement.write_text(json.dumps(summary))
                failure.write_text(
                    "{not-json" if corruption == "malformed_failure" else json.dumps(record)
                )
                self.output = Path(self.temporary.name) / corruption
                report = self.analyze()
                run = report["cases"]["treatment"]["runs"][0]
                self.assertEqual(run["goodput"], 110)
                self.assertEqual(run["p99_ms"], 10)
                self.assertFalse(run["valid"])
                self.assertTrue(run["controller_failed"])
                self.assertEqual(run["status"], "failed")
                self.assertTrue(run["errors"])
                if corruption != "malformed_failure":
                    self.assertTrue(
                        any(
                            "synthetic original reason" in reason
                            for reason in run["failure_reasons"]
                        )
                    )
                if corruption in (
                    "metadata_not_object",
                    "workers_missing",
                    "clock_missing",
                    "clock_not_object",
                    "malformed_failure",
                ):
                    self.assertIsNone(
                        run["resources"]["worker_cpu_core_seconds_per_elapsed_second"]
                    )
                if corruption == "requested_conflict":
                    self.assertTrue(any("conflict" in error for error in run["errors"]))
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)

    def test_present_malformed_normal_summary_is_not_masked_by_failed_fallback(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        measurement, _ = self.fail_saved_run()
        normal = measurement.parents[1] / "experiment.json"
        normal.write_text("{malformed normal")
        report = self.analyze()
        run = report["cases"]["treatment"]["runs"][0]
        self.assertEqual(run["measurement_origin"], "experiment_summary")
        self.assertIsNone(run["goodput"])
        self.assertTrue(run["controller_failed"])
        self.assertFalse(run["valid"])
        self.assert_artifact_seal(run["artifact_seals"]["measurement"], normal)
        self.assertTrue(any("summary invalid" in error for error in run["errors"]))

    def test_normal_summary_cannot_override_failure_or_conflicting_failure_metadata(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        summary = json.loads(path.read_text())
        metadata = json.loads(json.dumps(summary["experiment"]))
        metadata["source_tree"]["sha256"] = "different-recorded-tree"
        (path.parent / "failure.json").write_text(
            json.dumps({"error": "cleanup original failure", "experiment": metadata})
        )
        report = self.analyze()
        run = report["cases"]["treatment"]["runs"][0]
        self.assertTrue(run["audit_valid"])
        self.assertTrue(run["controller_failed"])
        self.assertFalse(run["valid"])
        self.assertEqual(run["goodput"], 110)
        self.assertEqual(run["source_tree_sha256"], "same-tree")
        self.assertEqual(run["metadata_origin"], "experiment_summary.experiment")
        self.assertTrue(any("conflict" in error for error in run["errors"]))
        self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)

    def test_matching_progress_or_status_failure_invalidates_normal_measurement(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        entry = self.plan["schedule"][1]
        failed = {
            **entry,
            "status": "failed",
            "claim_valid": False,
            "error": "topic cleanup failed",
        }
        for name, record in (
            ("progress-001.json", failed),
            (
                "study_status.json",
                {
                    "scheduled": 2,
                    "failed": 1,
                    "incomplete": 0,
                    "all_evidence_valid": False,
                    "runs": [failed],
                },
            ),
        ):
            with self.subTest(name=name):
                path = self.root / name
                path.write_text(json.dumps(record))
                self.output = Path(self.temporary.name) / name
                report = self.analyze()
                run = report["cases"]["treatment"]["runs"][0]
                self.assertTrue(run["controller_failed"])
                self.assertEqual(run["status"], "failed")
                self.assertTrue(run["audit_valid"])
                self.assertEqual(run["goodput"], 110)
                self.assertFalse(run["valid"])
                self.assertIn(name, run["controller_failure_origin"])
                self.assert_artifact_seal(run["artifact_seals"]["controller"][0], path)
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)
                self.assertFalse(report["controller_evidence_complete"])
                path.unlink()

    def test_conflicting_controller_identities_are_unknown_not_attributed_failures(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        record = {**self.plan["schedule"][1], "status": "failed", "claim_valid": False}
        record["relative_output"] = "runs/not-the-recorded-directory"
        (self.root / "progress-001.json").write_text(json.dumps(record))
        report = self.analyze()
        run = report["cases"]["treatment"]["runs"][0]
        self.assertFalse(run["controller_failed"])
        self.assertFalse(run["valid"])
        self.assertTrue(
            any("conflicting controller run identity" in error for error in run["errors"])
        )
        self.assertFalse(report["controller_evidence_complete"])

    def test_conflicting_controller_status_records_are_explicit_and_failure_wins(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        entry = self.plan["schedule"][1]
        (self.root / "progress-001.json").write_text(
            json.dumps({**entry, "status": "completed", "claim_valid": True})
        )
        (self.root / "study_status.json").write_text(
            json.dumps(
                {
                    "scheduled": 2,
                    "failed": 1,
                    "incomplete": 0,
                    "all_evidence_valid": False,
                    "runs": [
                        {
                            **entry,
                            "status": "failed",
                            "claim_valid": False,
                            "error": "original cleanup",
                        }
                    ],
                }
            )
        )
        report = self.analyze()
        run = report["cases"]["treatment"]["runs"][0]
        self.assertTrue(run["controller_failed"])
        self.assertEqual(run["status"], "failed")
        self.assertFalse(run["valid"])
        self.assertTrue(any("conflicting controller" in error for error in run["errors"]))
        self.assertEqual(len(run["artifact_seals"]["controller"]), 2)

    def test_malformed_controller_artifacts_are_bounded_and_cannot_certify_root(self):
        self.add("baseline", 0, 100)
        path = self.root / "study_status.json"
        for index, value in enumerate(
            (
                "{bad-json",
                "[]",
                json.dumps({"runs": [None]}),
                json.dumps({"runs": {}, "failed": 0}),
                json.dumps({"runs": [], "nonfinite": float("inf")}),
            )
        ):
            with self.subTest(index=index):
                path.write_text(value)
                self.output = Path(self.temporary.name) / f"bad-controller-{index}"
                report = self.analyze()
                self.assertEqual(report["cases"]["baseline"]["goodput"]["mean"], 100)
                self.assertTrue(report["controller_errors"])
                self.assertFalse(report["controller_evidence_complete"])
                self.assertFalse(report["evidence_complete"])
                self.assert_artifact_seal(report["controller_artifact_seals"][0], path)

    def test_controller_matching_failure_survives_unrelated_invalid_sibling_records(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        failed = {
            **self.plan["schedule"][1],
            "status": "failed",
            "claim_valid": False,
            "error": "authoritative matching cleanup failure",
        }
        path = self.root / "study_status.json"
        for index, sibling in enumerate((None, {"unrelated": float("inf")})):
            with self.subTest(index=index):
                path.write_text(
                    json.dumps(
                        {
                            "scheduled": 2,
                            "failed": 1,
                            "incomplete": 0,
                            "all_evidence_valid": False,
                            "runs": [failed, sibling],
                        }
                    )
                )
                self.output = Path(self.temporary.name) / f"controller-invalid-sibling-{index}"
                report = self.analyze()
                baseline = report["cases"]["baseline"]["runs"][0]
                run = report["cases"]["treatment"]["runs"][0]
                self.assertFalse(baseline["controller_failed"])
                self.assertTrue(run["controller_failed"])
                self.assertFalse(run["valid"])
                self.assertEqual(run["status"], "failed")
                self.assertEqual(run["goodput"], 110)
                self.assertIn("authoritative matching cleanup failure", run["failure_reasons"])
                self.assertIn("study_status.json", run["controller_failure_origin"])
                self.assert_artifact_seal(run["artifact_seals"]["controller"][0], path)
                self.assertEqual(report["contrasts"]["treatment"]["n"], 1)
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)
                self.assertTrue(report["controller_errors"])
                self.assertFalse(report["controller_evidence_complete"])
                self.assertFalse(report["evidence_complete"])
                self.assertNotIn("runs", report["controller_status"])

    def test_controller_failure_alone_cannot_recover_orphan_measurement(self):
        self.add("treatment", 0, 110)
        _, failure = self.fail_saved_run()
        failure.unlink()
        (self.root / "progress-000.json").write_text(
            json.dumps(
                {
                    **self.plan["schedule"][0],
                    "status": "failed",
                    "claim_valid": False,
                    "error": "controller failed before recording experiment metadata",
                }
            )
        )
        run = self.analyze()["cases"]["treatment"]["runs"][0]
        self.assertTrue(run["controller_failed"])
        self.assertEqual(run["status"], "failed")
        self.assertIsNone(run["measurement_origin"])
        self.assertIsNone(run["goodput"])
        self.assertIsNone(run["resources"])

    def test_failed_artifact_and_resource_errors_do_not_overwrite_original_failure(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        measurement, failure = self.fail_saved_run()
        original = measurement.read_text()
        resources = measurement.parents[1] / "resources.jsonl"
        for index, corruption in enumerate(
            ("measurement_json", "measurement_type", "resource_json")
        ):
            with self.subTest(corruption=corruption):
                measurement.write_text(
                    "{bad-json"
                    if corruption == "measurement_json"
                    else "[]"
                    if corruption == "measurement_type"
                    else original
                )
                resources.write_text("not-json\n")
                self.output = Path(self.temporary.name) / f"secondary-error-{index}"
                run = self.analyze()["cases"]["treatment"]["runs"][0]
                self.assertEqual(run["status"], "failed")
                self.assertFalse(run["valid"])
                self.assert_artifact_seal(run["artifact_seals"]["failure"], failure)
                self.assertTrue(
                    any("synthetic original reason" in reason for reason in run["failure_reasons"])
                )
                if corruption == "resource_json":
                    self.assertEqual(run["goodput"], 110)
                    self.assertIsNone(
                        run["resources"]["worker_cpu_core_seconds_per_elapsed_second"]
                    )
                else:
                    self.assertIsNone(run["goodput"])

    def test_failed_missing_goodput_and_malformed_controls_keep_independent_cpu(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        measurement, failure = self.fail_saved_run()
        summary = json.loads(measurement.read_text())
        del summary["rates_per_second"]
        measurement.write_text(json.dumps(summary))
        record = json.loads(failure.read_text())
        record["experiment"]["source_tree"] = []
        failure.write_text(json.dumps(record))
        run = self.analyze()["cases"]["treatment"]["runs"][0]
        self.assertIsNone(run["goodput"])
        self.assertEqual(run["p99_ms"], 10)
        self.assertEqual(run["resources"]["worker_cpu_core_seconds_per_elapsed_second"], 1)
        self.assertIsNone(run["source_tree_sha256"])
        self.assertFalse(run["valid"])

    def test_invalid_and_missing_runs_are_retained_without_imputation(self):
        self.add("baseline", 0, 100)
        self.add("baseline", 1, 50, valid=False)
        self.add("baseline", 2, None)
        report = self.analyze()
        case = report["cases"]["baseline"]
        self.assertEqual(case["n"], 3)
        self.assertEqual(case["observed_count"], 2)
        self.assertEqual(case["valid_count"], 1)
        self.assertEqual(case["incomplete_count"], 1)
        self.assertEqual(case["goodput"]["mean"], 75)
        self.assertEqual(len(case["runs"]), 3)
        self.assertFalse(case["evidence_complete"])
        self.assertFalse(report["evidence_complete"])

    def test_single_run_ci_is_null_and_p99_mean_is_explicitly_not_pooled(self):
        self.add("baseline", 0, 100, p99=12)
        report = self.analyze()
        case = report["cases"]["baseline"]
        self.assertIsNone(case["goodput"]["ci95"])
        self.assertEqual(case["p99_ms_mean"], 12)
        self.assertIn("per-run", report["p99_population"])
        self.assertIn("not", report["p99_population"])

    def test_paired_repeat_differences_and_student_t_interval(self):
        for repeat, baseline, treatment in ((0, 100, 110), (1, 200, 220), (2, 300, 330)):
            self.add("baseline", repeat, baseline)
            self.add("treatment", repeat, treatment)
        report = self.analyze()
        contrast = report["contrasts"]["treatment"]
        self.assertEqual(contrast["n"], 3)
        self.assertEqual(contrast["valid_pair_count"], 3)
        self.assertEqual(contrast["goodput_difference"]["mean"], 20)
        lower, upper = contrast["goodput_difference"]["ci95"]
        # t(.975,2)=4.30265; sample SD(10,20,30)=10, SE=10/sqrt(3).
        self.assertAlmostEqual(lower, -4.841377, places=5)
        self.assertAlmostEqual(upper, 44.841377, places=5)

    def test_explicit_adjacent_contrasts_pair_each_metric_without_changing_goodput_aliases(self):
        self.plan["config"]["baseline_case"] = None
        self.plan["config"]["repeats"] = 2
        self.plan["config"]["cases"] = [
            {"case_id": "baseline", "rate": 100, "workers": 1, "batch_size": 1},
            {"case_id": "batch", "rate": 100, "workers": 1, "batch_size": 64},
            {"case_id": "vector", "rate": 100, "workers": 1, "batch_size": 64},
            {"case_id": "parallel", "rate": 100, "workers": 4, "batch_size": 64},
        ]
        self.plan["config"]["contrasts"] = [
            {"contrast_id": "transport", "baseline_case": "baseline", "treatment_case": "batch"},
            {"contrast_id": "vectorization", "baseline_case": "batch", "treatment_case": "vector"},
            {"contrast_id": "parallelism", "baseline_case": "vector", "treatment_case": "parallel"},
        ]
        for repeat in (0, 1):
            for name, p99, cores in (
                ("parallel", 8, 0.9 + repeat / 10),
                ("baseline", 30, 0.8 + repeat / 10),
                ("vector", 10, 0.5 + repeat / 10),
                ("batch", 20, 0.7 + repeat / 10),
            ):
                self.add(name, repeat, 100, p99=p99)
                self.set_worker_cores(name, repeat, cores)
        report = self.analyze()
        for name, cpu_difference, p99_difference in (
            ("transport", -0.1, -10),
            ("vectorization", -0.2, -10),
            ("parallelism", 0.4, -2),
        ):
            with self.subTest(contrast=name):
                contrast = report["contrasts"][name]
                self.assertEqual(contrast["planned_pair_count"], 2)
                self.assertEqual(contrast["n"], 2)
                self.assertEqual(contrast["valid_pair_count"], 2)
                self.assertEqual(contrast["goodput_difference"]["mean"], 0)
                self.assertEqual(contrast["metrics"]["goodput"]["pairs"], contrast["pairs"])
                self.assertEqual(contrast["p99_ms_difference"]["mean"], p99_difference)
                self.assertAlmostEqual(
                    contrast["worker_cpu_core_seconds_per_elapsed_second_difference"]["mean"],
                    cpu_difference,
                )
                cpu_pair = contrast["metrics"]["worker_cpu_core_seconds_per_elapsed_second"][
                    "pairs"
                ][0]
                self.assertEqual(
                    cpu_pair["baseline_cpu_observation_interval"]["elapsed_seconds"], 2
                )
                self.assertEqual(
                    cpu_pair["baseline_cpu_observation_interval"]["start_monotonic_ns"],
                    1_000_000_000,
                )
                self.assertEqual(
                    cpu_pair["baseline_cpu_observation_interval"]["end_monotonic_ns"], 3_000_000_000
                )
                for metric in contrast["metrics"].values():
                    self.assertEqual(metric["valid_pair_count"], 2)
                    self.assertEqual(metric["missing_pair_repeats"], [])

    def test_metric_specific_missingness_keeps_all_finite_invalid_observations(self):
        for repeat in range(3):
            self.add("baseline", repeat, 100, p99=20)
            self.add(
                "treatment",
                repeat,
                110 + 10 * repeat,
                valid=repeat != 2,
                p99=None if repeat == 0 else 10 - 5 * (repeat - 1),
            )
            self.set_worker_cores("baseline", repeat, 1)
            self.set_worker_cores("treatment", repeat, 0.5 if repeat != 2 else 0.4)
        resource = self.root / "runs/treatment/repeat-01/resources.jsonl"
        rows = [json.loads(line) for line in resource.read_text().splitlines()]
        resource.write_text(json.dumps(rows[1]) + "\n")
        contrast = self.analyze()["contrasts"]["treatment"]
        expected = {
            "goodput": (3, 2, [], 20),
            "p99_ms": (2, 1, [0], -12.5),
            "worker_cpu_core_seconds_per_elapsed_second": (2, 1, [1], -0.55),
        }
        for name, (available, valid, missing, average) in expected.items():
            with self.subTest(metric=name):
                metric = contrast["metrics"][name]
                self.assertEqual(metric["planned_pair_count"], 3)
                self.assertEqual(metric["n"], available)
                self.assertEqual(metric["valid_pair_count"], valid)
                self.assertEqual(metric["missing_pair_repeats"], missing)
                self.assertAlmostEqual(metric["difference_statistics"]["mean"], average)
                self.assertEqual(len(metric["pairs"]), available)

    def test_missing_optional_p99_shapes_do_not_erase_cpu_or_goodput(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text())
        for index, corruption in enumerate(
            ("missing_key", "missing_container", None, [], "bad", {"p99": None})
        ):
            with self.subTest(corruption=corruption):
                summary = json.loads(json.dumps(original))
                if corruption == "missing_key":
                    summary["latency_ms"] = {}
                elif corruption == "missing_container":
                    del summary["latency_ms"]
                else:
                    summary["latency_ms"] = corruption
                path.write_text(json.dumps(summary))
                self.output = Path(self.temporary.name) / f"p99-shape-{index}"
                report = self.analyze()
                metrics = report["contrasts"]["treatment"]["metrics"]
                self.assertEqual(metrics["goodput"]["valid_pair_count"], 1)
                self.assertEqual(
                    metrics["worker_cpu_core_seconds_per_elapsed_second"]["valid_pair_count"], 1
                )
                self.assertEqual(metrics["p99_ms"]["missing_pair_repeats"], [0])

    def test_missing_required_summary_metric_retains_other_pairs_but_not_complete_evidence(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text())
        for field in ("service_deadline_success", "rates_per_second"):
            with self.subTest(field=field):
                summary = json.loads(json.dumps(original))
                del summary[field]
                path.write_text(json.dumps(summary))
                self.output = Path(self.temporary.name) / f"missing-required-{field}"
                report = self.analyze()
                cpu = report["contrasts"]["treatment"]["metrics"][
                    "worker_cpu_core_seconds_per_elapsed_second"
                ]
                self.assertEqual(cpu["available_pair_count"], 1)
                self.assertEqual(cpu["valid_pair_count"], 0)
                self.assertFalse(report["evidence_complete"])
                self.assertEqual(
                    report["contrasts"]["treatment"]["metrics"]["p99_ms"]["available_pair_count"], 1
                )
                if field == "service_deadline_success":
                    self.assertEqual(report["contrasts"]["treatment"]["n"], 1)

    def add_process_cost_records(self, case="baseline", *, mode="process"):
        summary_path = self.root / f"runs/{case}/repeat-00/experiment.json"
        summary = json.loads(summary_path.read_text())
        summary["experiment"]["requested"]["resource_monitor_mode"] = mode
        self.plan["config"]["cases"][0]["resource_monitor_mode"] = mode
        summary["experiment"]["resource_monitor"] = (
            {
                "mode": "process",
                "pid": 101,
                "owned_spawn_pid": 101,
                "source_identity": {"pid": 100, "created_at": 1.0},
                "ready": {"pid": 101},
                "final": {"pid": 101},
            }
            if mode == "process"
            else {"mode": "thread", "pid": 100}
        )
        summary_path.write_text(json.dumps(summary))
        resource_path = summary_path.parent / "resources.jsonl"
        rows = [json.loads(line) for line in resource_path.read_text().splitlines()]
        for row in rows:
            seconds = row["monotonic_ns"] / 1e9
            row["source"] = {
                "pid": 100,
                "cpu_seconds": 10 + seconds,
                "rss_bytes": 1_000_000 + seconds * 100,
            }
            if mode == "process":
                row["observer"] = {
                    "pid": 101,
                    "cpu_seconds": 5 + seconds / 4,
                    "rss_bytes": 500_000 + seconds * 100,
                }
        resource_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return summary_path, resource_path

    def test_source_and_observer_costs_are_bound_separate_and_not_worker_cpu(self):
        self.add("baseline", 0, 100)
        self.add_process_cost_records()
        resources = self.analyze()["cases"]["baseline"]["runs"][0]["resources"]
        costs = resources["process_costs"]
        self.assertEqual(resources["worker_cpu_core_seconds_per_elapsed_second"], 1)
        self.assertEqual(costs["source"]["average_cores"], 1)
        self.assertEqual(costs["observer"]["average_cores"], 0.25)
        self.assertEqual(costs["combined_client"]["average_cores"], 1.25)
        self.assertEqual(costs["source"]["cpu_observation_interval"]["elapsed_seconds"], 2)
        self.assertEqual(costs["source"]["rss_bytes"]["peak"], 1_000_300)
        self.assertEqual(costs["observer"]["rss_bytes"]["peak"], 500_300)

    def test_optional_process_cost_failures_are_local_and_history_is_not_guessed(self):
        self.add("baseline", 0, 100)
        summary_path, resource_path = self.add_process_cost_records()
        original_summary = json.loads(summary_path.read_text())
        original_rows = [json.loads(line) for line in resource_path.read_text().splitlines()]
        for corruption in ("observer_pid", "source_reset", "observer_missing", "metadata_missing"):
            with self.subTest(corruption=corruption):
                summary = json.loads(json.dumps(original_summary))
                rows = json.loads(json.dumps(original_rows))
                if corruption == "observer_pid":
                    rows[2]["observer"]["pid"] = 999
                elif corruption == "source_reset":
                    rows[2]["source"]["cpu_seconds"] = 0
                elif corruption == "observer_missing":
                    del rows[2]["observer"]
                else:
                    del summary["experiment"]["resource_monitor"]
                summary_path.write_text(json.dumps(summary))
                resource_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
                self.output = Path(self.temporary.name) / f"process-cost-{corruption}"
                run = self.analyze()["cases"]["baseline"]["runs"][0]
                self.assertTrue(run["valid"])
                self.assertEqual(run["resources"]["worker_cpu_core_seconds_per_elapsed_second"], 1)
                costs = run["resources"]["process_costs"]
                self.assertIsNone(costs["combined_client"]["average_cores"])
                if corruption != "source_reset":
                    self.assertIsNone(costs["observer"]["average_cores"])
                if corruption == "source_reset" or corruption == "metadata_missing":
                    self.assertIsNone(costs["source"]["average_cores"])
                else:
                    self.assertEqual(costs["source"]["average_cores"], 1)

    def test_thread_observer_is_included_in_source_not_an_extra_zero_process(self):
        self.add("baseline", 0, 100)
        self.add_process_cost_records(mode="thread")
        costs = self.analyze()["cases"]["baseline"]["runs"][0]["resources"]["process_costs"]
        self.assertEqual(costs["source"]["average_cores"], 1)
        self.assertTrue(costs["observer"]["included_in_source"])
        self.assertIsNone(costs["observer"]["average_cores"])
        self.assertIsNone(costs["combined_client"]["average_cores"])

    def test_cpu_identity_counter_and_endpoint_errors_are_metric_local(self):
        for case in self.plan["config"]["cases"]:
            case["workers"] = 2
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        summary_path = self.root / "runs/treatment/repeat-00/experiment.json"
        resource_path = summary_path.parent / "resources.jsonl"
        original_summary = json.loads(summary_path.read_text())
        original_rows = [json.loads(line) for line in resource_path.read_text().splitlines()]
        for corruption in (
            "missing_verified",
            "duplicate_verified",
            "wrong_verified_count",
            "wrong_actual_pid",
            "duplicate_actual_pid",
            "missing_actual_worker",
            "reset_hidden_by_sum",
            "one_sample",
            "same_timestamps",
            "missing_cpu",
        ):
            with self.subTest(corruption=corruption):
                summary = json.loads(json.dumps(original_summary))
                rows = json.loads(json.dumps(original_rows))
                if corruption == "missing_verified":
                    del summary["experiment"]["workers"]
                elif corruption == "duplicate_verified":
                    summary["experiment"]["workers"][1]["pid"] = 42
                elif corruption == "wrong_verified_count":
                    summary["experiment"]["workers"].pop()
                elif corruption == "wrong_actual_pid":
                    rows[2]["workers"][0]["pid"] = 99
                elif corruption == "duplicate_actual_pid":
                    for row in rows:
                        row["workers"][1]["pid"] = 42
                elif corruption == "missing_actual_worker":
                    for row in rows:
                        row["workers"].pop()
                elif corruption == "reset_hidden_by_sum":
                    rows[2]["workers"][0]["cpu_seconds"] = 0.5
                    rows[2]["workers"][1]["cpu_seconds"] = 3
                elif corruption == "one_sample":
                    rows = [rows[1]]
                elif corruption == "same_timestamps":
                    rows = [rows[1], rows[2]]
                    rows[1]["monotonic_ns"] = rows[0]["monotonic_ns"]
                else:
                    rows[2]["workers"][0]["cpu_seconds"] = None
                summary_path.write_text(json.dumps(summary))
                resource_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
                self.output = Path(self.temporary.name) / f"cpu-{corruption}"
                report = self.analyze()
                run = report["cases"]["treatment"]["runs"][0]
                self.assertTrue(run["valid"])
                self.assertTrue(run["resources"]["cpu_errors"])
                self.assertIsNone(run["resources"]["worker_cpu_core_seconds_per_elapsed_second"])
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 1)
                metric = report["contrasts"]["treatment"]["metrics"][
                    "worker_cpu_core_seconds_per_elapsed_second"
                ]
                self.assertEqual(metric["valid_pair_count"], 0)
                self.assertEqual(metric["missing_pair_repeats"], [0])

    def test_invalid_explicit_contrasts_do_not_silently_fall_back(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        self.plan["config"]["baseline_case"] = None
        self.plan["config"]["contrasts"] = []
        with self.assertRaises(ValueError):
            self.analyze()
        self.assertFalse(self.output.exists())

    def test_negative_operand_invalidates_only_its_metric_not_a_signed_improvement(self):
        self.add("baseline", 0, 100, p99=20)
        self.add("treatment", 0, 90, p99=-1)
        report = self.analyze()
        contrast = report["contrasts"]["treatment"]
        self.assertEqual(contrast["goodput_difference"]["mean"], -10)
        self.assertEqual(contrast["valid_pair_count"], 1)
        p99 = contrast["metrics"]["p99_ms"]
        self.assertEqual(p99["n"], 1)
        self.assertEqual(p99["valid_pair_count"], 0)
        self.assertEqual(p99["difference_statistics"]["mean"], -21)

    def test_explicit_repetition_count_is_strict_and_never_invents_legacy_trials(self):
        self.add("baseline", 0, 100)
        for value in (True, False, None, 0, 21, 2.0, "2"):
            with self.subTest(value=value):
                self.plan["config"]["repeats"] = value
                self.output = Path(self.temporary.name) / f"bad-repeats-{value!s}"
                with self.assertRaisesRegex(ValueError, "repeats"):
                    self.analyze()
                self.assertFalse(self.output.exists())
        del self.plan["config"]["repeats"]
        self.output = Path(self.temporary.name) / "legacy-repeats"
        case = self.analyze()["cases"]["baseline"]
        self.assertEqual(case["planned_count"], 1)

    def test_score_support_is_bounded_explicit_and_kept_in_invalid_observations(self):
        self.add("baseline", 0, 100, valid=False)
        self.add("treatment", 0, 110)
        path = self.root / "runs/baseline/repeat-00/experiment.json"
        summary = json.loads(path.read_text())
        summary["counts"] = {
            "scheduled": 40,
            "sent": 40,
            "input_acknowledged": 38,
            "completed": 30,
            "timely": 25,
            "expired": 4,
            "invalid": 2,
            "unsent": 0,
        }
        summary["missing_acknowledged_ids"] = ["unresolved-1", "unresolved-2"]
        summary["unknown_ack_ids"] = ["ambiguous-1", "ambiguous-2"]
        path.write_text(json.dumps(summary))
        report = self.analyze()
        support = report["cases"]["baseline"]["runs"][0]["score_support"]
        self.assertEqual(support["completed"], 30)
        self.assertEqual(support["late_scored"], 5)
        self.assertEqual(support["unresolved_acknowledged_count"], 2)
        self.assertEqual(support["unknown_ack_count"], 2)
        self.assertNotIn("missing_acknowledged_ids", support)
        pair = report["contrasts"]["treatment"]["metrics"]["p99_ms"]["pairs"][0]
        self.assertFalse(pair["valid"])
        self.assertEqual(pair["baseline_score_support"], support)
        # A later change to the source artifact cannot alter a completed report.
        summary["missing_acknowledged_ids"].append("later")
        path.write_text(json.dumps(summary))
        self.assertEqual(support["unresolved_acknowledged_count"], 2)

    def test_missing_or_malformed_score_support_is_unknown_not_zero(self):
        self.add("baseline", 0, 100)
        path = self.root / "runs/baseline/repeat-00/experiment.json"
        original = json.loads(path.read_text())
        for index, value in enumerate((None, [""], [True], ["duplicate", "duplicate"])):
            with self.subTest(value=value):
                summary = json.loads(json.dumps(original))
                summary["counts"] = {"completed": 2, "timely": 3}
                summary["missing_acknowledged_ids"] = value
                summary["unknown_ack_ids"] = value
                path.write_text(json.dumps(summary))
                self.output = Path(self.temporary.name) / f"unknown-support-{index}"
                support = self.analyze()["cases"]["baseline"]["runs"][0]["score_support"]
                self.assertIsNone(support["late_scored"])
                self.assertIsNone(support["unresolved_acknowledged_count"])
                self.assertIsNone(support["unknown_ack_count"])

    def test_resources_use_only_measurement_window_and_correct_units(self):
        self.add("baseline", 0, 100)
        resources = self.analyze()["cases"]["baseline"]["runs"][0]["resources"]
        self.assertEqual(resources["complete_sample_count"], 3)
        self.assertEqual(resources["total_lag"]["start"], 2)
        self.assertEqual(resources["total_lag"]["end"], 6)
        self.assertEqual(resources["total_lag"]["max"], 6)
        self.assertEqual(resources["total_lag"]["slope_per_second"], 2)
        self.assertEqual(
            resources["worker_rss_sum_bytes"], {"start": 1000, "end": 3000, "peak": 3000}
        )
        self.assertEqual(resources["worker_cpu_core_seconds_per_elapsed_second"], 1)

    def test_different_rates_are_not_paired(self):
        self.plan["config"]["cases"][1]["rate"] = 200
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 200)
        report = self.analyze()
        self.assertEqual(report["contrasts"]["treatment"]["status"], "not_comparable")

    def test_different_models_or_source_corpora_are_not_valid_paired_evidence(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for control in ("bundle_id", "source_sha256", "source_tree_sha256"):
            with self.subTest(control=control):
                changed = json.loads(json.dumps(original))
                if control == "source_tree_sha256":
                    changed["experiment"]["source_tree"]["sha256"] = "different-control"
                else:
                    changed[control] = "different-control"
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"report-{control}"
                report = self.analyze()
                self.assertFalse(report["controls_consistent"])
                self.assertFalse(report["evidence_complete"])
                contrast = report["contrasts"]["treatment"]
                self.assertEqual(1, contrast["n"])
                self.assertEqual(0, contrast["valid_pair_count"])
                self.assertFalse(contrast["pairs"][0]["valid"])
                self.assertEqual(10, contrast["goodput_difference"]["mean"])

    def test_missing_model_or_source_identity_is_unknown_not_complete_controls(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for control in ("bundle_id", "source_sha256", "source_tree_sha256"):
            with self.subTest(control=control):
                changed = json.loads(json.dumps(original))
                if control == "source_tree_sha256":
                    del changed["experiment"]["source_tree"]["sha256"]
                else:
                    del changed[control]
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"unknown-{control}"
                report = self.analyze()
                self.assertTrue(report["controls_unknown"])
                self.assertFalse(report["evidence_complete"])
                self.assertEqual(0, report["contrasts"]["treatment"]["valid_pair_count"])
                self.assertEqual(110, report["cases"]["treatment"]["goodput"]["mean"])

    def test_actual_scoring_mode_must_match_the_planned_treatment(self):
        self.plan["config"]["cases"][0]["scoring_mode"] = "per_record"
        self.add("baseline", 0, 100)
        path = self.root / "runs/baseline/repeat-00/experiment.json"
        summary = json.loads(path.read_text(encoding="utf-8"))
        summary["experiment"]["requested"]["scoring_mode"] = "vectorized"
        path.write_text(json.dumps(summary), encoding="utf-8")
        report = self.analyze()
        case = report["cases"]["baseline"]
        self.assertEqual(0, case["valid_count"])
        self.assertFalse(case["evidence_complete"])
        self.assertEqual(100, case["goodput"]["mean"])
        self.assertTrue(any("scoring_mode" in error for error in case["runs"][0]["errors"]))

    def test_declared_treatment_modes_can_differ_without_equating_executable_paths(self):
        self.plan["config"]["cases"][0]["scoring_mode"] = "per_record"
        self.plan["config"]["cases"][1]["scoring_mode"] = "vectorized"
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        summary = json.loads(path.read_text(encoding="utf-8"))
        summary["experiment"]["runtime"]["executable"] = "/other/venv/bin/python"
        # A CPU mask is a set: reordered IDs do not change its allocation.
        summary["experiment"]["requested"]["worker_cpu_ids"] = [2, 0]
        path.write_text(json.dumps(summary), encoding="utf-8")
        report = self.analyze()
        self.assertTrue(report["evidence_complete"])
        self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 1)

    def test_source_encoding_mode_mismatch_or_missing_is_not_inferred_from_history(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for actual in ("prepared", None):
            with self.subTest(actual=actual):
                changed = json.loads(json.dumps(original))
                if actual is None:
                    del changed["experiment"]["requested"]["source_encoding_mode"]
                else:
                    changed["experiment"]["requested"]["source_encoding_mode"] = actual
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"source-mode-{actual}"
                report = self.analyze()
                case = report["cases"]["treatment"]
                self.assertEqual(case["valid_count"], 0)
                self.assertEqual(case["goodput"]["mean"], 110)
                self.assertFalse(report["evidence_complete"])
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)
                self.assertTrue(
                    any("source_encoding_mode" in error for error in case["runs"][0]["errors"])
                )

    def test_declared_source_encoding_treatment_difference_is_comparable(self):
        self.plan["config"]["cases"][1]["source_encoding_mode"] = "prepared"
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        report = self.analyze()
        self.assertTrue(report["evidence_complete"])
        self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 1)
        self.assertEqual(report["contrasts"]["treatment"]["goodput_difference"]["mean"], 10)

    def test_matching_invalid_source_encoding_modes_are_not_valid_controls(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for index, value in enumerate(("untracked", "", True, None)):
            with self.subTest(value=value):
                self.plan["config"]["cases"][1]["source_encoding_mode"] = value
                changed = json.loads(json.dumps(original))
                changed["experiment"]["requested"]["source_encoding_mode"] = value
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"invalid-source-mode-{index}"
                report = self.analyze()
                self.assertFalse(report["evidence_complete"])
                self.assertEqual(report["cases"]["treatment"]["goodput"]["mean"], 110)
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)

    def test_resource_monitor_mode_mismatch_or_missing_is_not_inferred_from_history(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for actual in ("process", None):
            with self.subTest(actual=actual):
                changed = json.loads(json.dumps(original))
                if actual is None:
                    del changed["experiment"]["requested"]["resource_monitor_mode"]
                else:
                    changed["experiment"]["requested"]["resource_monitor_mode"] = actual
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"resource-mode-{actual}"
                report = self.analyze()
                case = report["cases"]["treatment"]
                self.assertEqual(case["valid_count"], 0)
                self.assertEqual(case["goodput"]["mean"], 110)
                self.assertFalse(report["evidence_complete"])
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)
                self.assertTrue(
                    any("resource_monitor_mode" in error for error in case["runs"][0]["errors"])
                )

    def test_declared_resource_monitor_treatment_difference_is_comparable(self):
        self.plan["config"]["cases"][1]["resource_monitor_mode"] = "process"
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        report = self.analyze()
        self.assertTrue(report["evidence_complete"])
        self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 1)
        self.assertEqual(report["contrasts"]["treatment"]["goodput_difference"]["mean"], 10)

    def test_matching_invalid_resource_monitor_modes_are_not_valid_controls(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for index, value in enumerate(("untracked", "", True, None)):
            with self.subTest(value=value):
                self.plan["config"]["cases"][1]["resource_monitor_mode"] = value
                changed = json.loads(json.dumps(original))
                changed["experiment"]["requested"]["resource_monitor_mode"] = value
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"invalid-resource-mode-{index}"
                report = self.analyze()
                self.assertFalse(report["evidence_complete"])
                self.assertEqual(report["cases"]["treatment"]["goodput"]["mean"], 110)
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)

    def test_source_poll_tail_mismatch_or_missing_retains_only_descriptive_evidence(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for actual in (500_000, None):
            with self.subTest(actual=actual):
                changed = json.loads(json.dumps(original))
                if actual is None:
                    del changed["experiment"]["requested"]["source_poll_tail_ns"]
                else:
                    changed["experiment"]["requested"]["source_poll_tail_ns"] = actual
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"source-tail-{actual}"
                report = self.analyze()
                case = report["cases"]["treatment"]
                self.assertEqual(case["valid_count"], 0)
                self.assertEqual(case["goodput"]["mean"], 110)
                self.assertFalse(report["evidence_complete"])
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)
                self.assertTrue(
                    any("source_poll_tail_ns" in error for error in case["runs"][0]["errors"])
                )

    def test_declared_source_poll_tail_treatment_difference_is_comparable(self):
        self.plan["config"]["cases"][1]["source_poll_tail_ns"] = 500_000
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        report = self.analyze()
        self.assertTrue(report["evidence_complete"])
        self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 1)
        self.assertEqual(report["contrasts"]["treatment"]["goodput_difference"]["mean"], 10)

    def test_matching_invalid_source_poll_tails_do_not_become_valid_controls(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for index, value in enumerate((False, -1, 1_000_001, 0.0)):
            with self.subTest(value=value):
                self.plan["config"]["cases"][1]["source_poll_tail_ns"] = value
                changed = json.loads(json.dumps(original))
                changed["experiment"]["requested"]["source_poll_tail_ns"] = value
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"invalid-source-tail-{index}"
                report = self.analyze()
                self.assertFalse(report["evidence_complete"])
                self.assertEqual(report["cases"]["treatment"]["goodput"]["mean"], 110)
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)

    def test_actual_shared_controls_must_match_the_declared_plan(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        mismatches = {
            "warmup_seconds": 2,
            "measure_seconds": 4,
            "drain_seconds": 2,
            "ttl_ms": 500,
            "max_records": 2000,
            "source_cpu_ids": [1, 3],
            "worker_cpu_ids": [1, 3],
            "bootstrap_servers": "127.0.0.1:9092",
        }
        for field, value in mismatches.items():
            with self.subTest(field=field):
                changed = json.loads(json.dumps(original))
                changed["experiment"]["requested"][field] = value
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"shared-{field}"
                report = self.analyze()
                run = report["cases"]["treatment"]["runs"][0]
                self.assertFalse(run["valid"])
                self.assertTrue(any(field in error for error in run["errors"]))
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)
                self.assertFalse(report["contrasts"]["treatment"]["pairs"][0]["controls_match"])
                self.assertEqual(report["contrasts"]["treatment"]["goodput_difference"]["mean"], 10)
                self.assertFalse(report["evidence_complete"])

    def test_missing_shared_control_and_boolean_phase_are_not_silently_defaulted(self):
        self.add("baseline", 0, 100)
        path = self.root / "runs/baseline/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for missing in ("ttl_ms", "source_cpu_ids", "worker_cpu_ids", "bootstrap_servers"):
            with self.subTest(missing=missing):
                changed = json.loads(json.dumps(original))
                del changed["experiment"]["requested"][missing]
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"missing-shared-{missing}"
                report = self.analyze()
                run = report["cases"]["baseline"]["runs"][0]
                self.assertFalse(run["valid"])
                self.assertTrue(any(missing in error for error in run["errors"]))
        original["experiment"]["requested"]["warmup_seconds"] = True
        path.write_text(json.dumps(original), encoding="utf-8")
        self.output = Path(self.temporary.name) / "boolean-phase"
        self.assertFalse(self.analyze()["cases"]["baseline"]["runs"][0]["valid"])

    def test_runtime_partition_and_broker_differences_are_descriptive_not_valid_pairs(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        resource_path = path.parent / "resources.jsonl"
        original = json.loads(path.read_text(encoding="utf-8"))
        resources = [json.loads(line) for line in resource_path.read_text().splitlines()]
        for field, value in (
            ("python", "3.12.8 different fixture"),
            ("platform", "Windows different fixture"),
            ("packages", {"numpy": "changed", "xgboost": "fixture"}),
            ("librdkafka", "changed"),
            ("broker_environment_sha256", "b" * 64),
            ("partitions", 2),
        ):
            with self.subTest(field=field):
                changed = json.loads(json.dumps(original))
                rows = json.loads(json.dumps(resources))
                if field in ("broker_environment_sha256", "partitions"):
                    changed["experiment"][field] = value
                else:
                    changed["experiment"]["runtime"][field] = value
                if field == "partitions":
                    for row in rows:
                        row["partitions"].append({"partition": 1, "lag": 0})
                path.write_text(json.dumps(changed), encoding="utf-8")
                resource_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
                self.output = Path(self.temporary.name) / f"environment-{field}"
                report = self.analyze()
                pair = report["contrasts"]["treatment"]["pairs"][0]
                self.assertFalse(pair["controls_match"])
                self.assertFalse(pair["valid"])
                self.assertTrue(any(field in error for error in pair["comparison_errors"]))
                self.assertEqual(report["contrasts"]["treatment"]["goodput_difference"]["mean"], 10)
                self.assertFalse(report["controls_consistent"])
                self.assertFalse(report["evidence_complete"])

    def test_historical_missing_or_malformed_environment_is_unknown_without_losing_metrics(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        path = self.root / "runs/treatment/repeat-00/experiment.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for corruption in (
            "runtime_missing",
            "runtime_wrong_type",
            "python_missing",
            "platform_missing",
            "packages_empty",
            "package_version_missing",
            "librdkafka_missing",
            "broker_missing",
            "broker_not_sha256",
            "partitions_missing",
            "partitions_boolean",
        ):
            with self.subTest(corruption=corruption):
                changed = json.loads(json.dumps(original))
                metadata = changed["experiment"]
                if corruption == "runtime_missing":
                    del metadata["runtime"]
                elif corruption == "runtime_wrong_type":
                    metadata["runtime"] = []
                elif corruption.endswith("_missing") and corruption.split("_")[0] in (
                    "python",
                    "platform",
                    "librdkafka",
                ):
                    del metadata["runtime"][corruption.split("_")[0]]
                elif corruption == "packages_empty":
                    metadata["runtime"]["packages"] = {}
                elif corruption == "package_version_missing":
                    metadata["runtime"]["packages"]["xgboost"] = None
                elif corruption == "broker_missing":
                    del metadata["broker_environment_sha256"]
                elif corruption == "broker_not_sha256":
                    metadata["broker_environment_sha256"] = "not-a-checksum"
                elif corruption == "partitions_missing":
                    del metadata["partitions"]
                else:
                    metadata["partitions"] = True
                path.write_text(json.dumps(changed), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"historical-{corruption}"
                report = self.analyze()
                run = report["cases"]["treatment"]["runs"][0]
                self.assertEqual(run["goodput"], 110)
                self.assertTrue(run["audit_valid"])
                self.assertTrue(run["errors"])
                self.assertTrue(report["controls_unknown"])
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)
                self.assertFalse(report["evidence_complete"])

    def test_consistent_run_fingerprints_cannot_replace_the_frozen_plan_environment(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        for case in ("baseline", "treatment"):
            path = self.root / f"runs/{case}/repeat-00/experiment.json"
            summary = json.loads(path.read_text(encoding="utf-8"))
            summary["experiment"]["broker_environment_sha256"] = "b" * 64
            path.write_text(json.dumps(summary), encoding="utf-8")
        report = self.analyze()
        pair = report["contrasts"]["treatment"]["pairs"][0]
        self.assertFalse(pair["controls_match"])
        self.assertFalse(pair["valid"])
        self.assertTrue(any("frozen" in error for error in pair["comparison_errors"]))
        self.assertEqual(report["contrasts"]["treatment"]["goodput_difference"]["mean"], 10)
        self.assertFalse(report["controls_consistent"])
        self.assertFalse(report["evidence_complete"])

    def test_identical_malformed_package_maps_do_not_become_comparable(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        originals = {
            case: json.loads((self.root / f"runs/{case}/repeat-00/experiment.json").read_text())
            for case in ("baseline", "treatment")
        }
        for name, packages in (
            ("not_mapping", ["numpy", "fixture"]),
            ("empty_name", {"": "fixture"}),
            ("blank_name", {" ": "fixture"}),
            ("blank_version", {"numpy": " "}),
            ("boolean_version", {"numpy": True}),
            ("nonfinite_version", {"numpy": float("inf")}),
        ):
            with self.subTest(name=name):
                for case, original in originals.items():
                    summary = json.loads(json.dumps(original))
                    summary["experiment"]["runtime"]["packages"] = packages
                    path = self.root / f"runs/{case}/repeat-00/experiment.json"
                    path.write_text(json.dumps(summary))
                self.output = Path(self.temporary.name) / f"packages-{name}"
                report = self.analyze()
                self.assertEqual(report["contrasts"]["treatment"]["goodput_difference"]["mean"], 10)
                self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 0)
                self.assertTrue(report["controls_unknown"])
                for case in ("baseline", "treatment"):
                    run = report["cases"][case]["runs"][0]
                    self.assertTrue(run["audit_valid"])
                    self.assertTrue(any("runtime.packages" in error for error in run["errors"]))

    def test_identically_invalid_declared_and_observed_cpu_masks_are_rejected(self):
        self.add("baseline", 0, 100)
        path = self.root / "runs/baseline/repeat-00/experiment.json"
        original = json.loads(path.read_text())
        plan = json.loads(json.dumps(self.plan))
        for field in ("source_cpu_ids", "worker_cpu_ids"):
            for name, mask in (
                ("empty", []),
                ("duplicate", [0, 0]),
                ("negative", [-1]),
                ("boolean", [True]),
                ("text", "0,2"),
            ):
                with self.subTest(field=field, name=name):
                    self.plan = json.loads(json.dumps(plan))
                    self.plan["config"][field] = mask
                    summary = json.loads(json.dumps(original))
                    summary["experiment"]["requested"][field] = mask
                    path.write_text(json.dumps(summary))
                    self.output = Path(self.temporary.name) / f"mask-{field}-{name}"
                    report = self.analyze()
                    run = report["cases"]["baseline"]["runs"][0]
                    self.assertEqual(run["goodput"], 100)
                    self.assertTrue(run["audit_valid"])
                    self.assertFalse(run["comparison_controls_valid"])
                    self.assertTrue(any(field in error for error in run["errors"]))

    def test_incomplete_or_invalid_shared_plan_metadata_remains_descriptive(self):
        self.add("baseline", 0, 100)
        plan = json.loads(json.dumps(self.plan))
        for corruption in (
            "common_missing",
            "common_not_object",
            "ttl_missing",
            "source_mask_missing",
            "worker_mask_missing",
            "bootstrap_missing",
            "broker_hash_missing",
            "broker_hash_invalid",
            "boolean_phase",
        ):
            with self.subTest(corruption=corruption):
                self.plan = json.loads(json.dumps(plan))
                config = self.plan["config"]
                if corruption == "common_missing":
                    del config["common"]
                elif corruption == "common_not_object":
                    config["common"] = []
                elif corruption == "ttl_missing":
                    del config["common"]["ttl_ms"]
                elif corruption == "source_mask_missing":
                    del config["source_cpu_ids"]
                elif corruption == "worker_mask_missing":
                    del config["worker_cpu_ids"]
                elif corruption == "bootstrap_missing":
                    del config["bootstrap_servers"]
                elif corruption == "broker_hash_missing":
                    del config["broker_environment_sha256"]
                elif corruption == "broker_hash_invalid":
                    config["broker_environment_sha256"] = "g" * 64
                else:
                    config["common"]["warmup_seconds"] = True
                self.output = Path(self.temporary.name) / f"plan-{corruption}"
                report = self.analyze()
                run = report["cases"]["baseline"]["runs"][0]
                self.assertEqual(run["goodput"], 100)
                self.assertTrue(run["audit_valid"])
                self.assertFalse(run["comparison_controls_valid"])
                self.assertTrue(run["errors"])
                self.assertFalse(report["evidence_complete"])

    def test_matching_malformed_phase_and_endpoint_values_are_not_valid_controls(self):
        self.add("baseline", 0, 100)
        path = self.root / "runs/baseline/repeat-00/experiment.json"
        original = json.loads(path.read_text())
        plan = json.loads(json.dumps(self.plan))
        for index, (field, value) in enumerate(
            (
                ("ttl_ms", None),
                ("warmup_seconds", "1"),
                ("max_records", "1000"),
                ("bootstrap_servers", None),
                ("bootstrap_servers", " "),
            )
        ):
            with self.subTest(field=field, value=value):
                self.plan = json.loads(json.dumps(plan))
                config = self.plan["config"]
                container = config if field == "bootstrap_servers" else config["common"]
                container[field] = value
                summary = json.loads(json.dumps(original))
                summary["experiment"]["requested"][field] = value
                path.write_text(json.dumps(summary))
                self.output = Path(self.temporary.name) / f"malformed-{index}-{field}"
                report = self.analyze()
                run = report["cases"]["baseline"]["runs"][0]
                self.assertEqual(run["goodput"], 100)
                self.assertTrue(run["audit_valid"])
                self.assertFalse(run["comparison_controls_valid"])
                self.assertTrue(any(field in error for error in run["errors"]))
                self.assertFalse(report["evidence_complete"])

    def test_explicit_unrestricted_masks_and_numeric_durations_remain_comparable(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        self.plan["config"]["broker_environment_sha256"] = "A" * 64
        for field in ("source_cpu_ids", "worker_cpu_ids"):
            self.plan["config"][field] = None
        for case in ("baseline", "treatment"):
            path = self.root / f"runs/{case}/repeat-00/experiment.json"
            summary = json.loads(path.read_text())
            requested = summary["experiment"]["requested"]
            for field in ("source_cpu_ids", "worker_cpu_ids"):
                requested[field] = None
            for field in ("warmup_seconds", "measure_seconds", "drain_seconds", "ttl_ms"):
                requested[field] = float(requested[field])
            path.write_text(json.dumps(summary))
        report = self.analyze()
        self.assertTrue(report["evidence_complete"])
        self.assertEqual(report["contrasts"]["treatment"]["valid_pair_count"], 1)

    def test_nonfinite_requested_metadata_does_not_prevent_finite_metric_reporting(self):
        self.add("baseline", 0, 100)
        path = self.root / "runs/baseline/repeat-00/experiment.json"
        summary = json.loads(path.read_text())
        summary["experiment"]["requested"]["warmup_seconds"] = float("inf")
        path.write_text(json.dumps(summary))
        report = self.analyze()
        run = report["cases"]["baseline"]["runs"][0]
        self.assertEqual(run["goodput"], 100)
        self.assertTrue(run["audit_valid"])
        self.assertEqual(run["status"], "invalid_artifact")
        self.assertFalse(run["comparison_controls_valid"])
        self.assertTrue(run["errors"])
        self.assertFalse(report["evidence_complete"])

    def test_controller_cleanup_failure_prevents_complete_study_evidence(self):
        self.add("baseline", 0, 100)
        self.add("treatment", 0, 110)
        status = {"scheduled": 2, "failed": 1, "incomplete": 0, "all_evidence_valid": False}
        (self.root / "study_status.json").write_text(json.dumps(status), encoding="utf-8")
        report = self.analyze()
        self.assertFalse(report["evidence_complete"])
        self.assertEqual(100, report["cases"]["baseline"]["goodput"]["mean"])
        self.assertEqual(110, report["cases"]["treatment"]["goodput"]["mean"])

    def test_incoherent_resource_evidence_cannot_certify_a_case(self):
        self.add("baseline", 0, 100)
        path = self.root / "runs/baseline/repeat-00/resources.jsonl"
        original = [json.loads(line) for line in path.read_text().splitlines()]
        for corruption in (
            "partition_coverage",
            "negative_rss",
            "missing_timestamp",
        ):
            with self.subTest(corruption=corruption):
                rows = json.loads(json.dumps(original))
                if corruption == "partition_coverage":
                    rows[2]["partitions"] = []
                elif corruption == "negative_rss":
                    rows[2]["workers"][0]["rss_bytes"] = -1
                else:
                    del rows[2]["monotonic_ns"]
                path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
                self.output = Path(self.temporary.name) / f"resource-{corruption}"
                report = self.analyze()
                case = report["cases"]["baseline"]
                self.assertFalse(case["resource_evidence_complete"])
                self.assertFalse(case["evidence_complete"])
                self.assertTrue(case["runs"][0]["resources"]["errors"])
                self.assertEqual(case["valid_count"], 0)

    def test_duplicate_schedule_entries_and_outside_paths_fail(self):
        self.add("baseline", 0, 100)
        self.plan["schedule"].append(dict(self.plan["schedule"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.analyze()
        self.plan["schedule"] = [
            {"case_id": "baseline", "repeat": 0, "relative_output": "../outside"}
        ]
        with self.assertRaisesRegex(ValueError, "inside|relative"):
            self.analyze()

    @unittest.skipUnless(
        importlib.util.find_spec("matplotlib"), "install the research dependency group"
    )
    def test_figures_include_invalid_and_missing_runs_and_refuse_overwrite(self):
        self.add("baseline", 0, 100, valid=False)
        self.add("baseline", 1, 110)
        self.add("treatment", 0, None)
        report = self.analyze()
        paths = render_study(report, self.output)
        self.assertEqual(len(paths), 6)
        for path in paths:
            self.assertGreater(path.stat().st_size, 100)
            if path.suffix == ".svg":
                self.assertIn("<svg", path.read_text(encoding="utf-8"))
            else:
                self.assertEqual(path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        with self.assertRaises(FileExistsError):
            render_study(report, self.output)


if __name__ == "__main__":
    unittest.main()
