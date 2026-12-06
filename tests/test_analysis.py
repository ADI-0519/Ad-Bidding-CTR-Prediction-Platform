"""Study statistics use tiny synthetic summaries, never claimed performance."""

import importlib.util
import json
import unittest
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
                "common": {"ttl_ms": 250},
                "cases": [
                    {"case_id": "baseline", "rate": 100},
                    {"case_id": "treatment", "rate": 100},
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
                "requested": {"rate": 100},
                "source_tree": {"sha256": "same-tree"},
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
                    "workers": [{"pid": 42, "cpu_seconds": cpu, "rss_bytes": rss}],
                }
            )
        (run_dir / "resources.jsonl").write_text("".join(json.dumps(row) + "\n" for row in samples))

    def analyze(self):
        (self.root / "plan.json").write_text(json.dumps(self.plan), encoding="utf-8")
        return analyze_study(self.root, self.output)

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
            "pid_change",
            "cpu_reset",
            "partition_coverage",
            "negative_rss",
            "missing_timestamp",
        ):
            with self.subTest(corruption=corruption):
                rows = json.loads(json.dumps(original))
                if corruption == "pid_change":
                    rows[2]["workers"][0]["pid"] = 99
                elif corruption == "cpu_reset":
                    rows[2]["workers"][0]["cpu_seconds"] = 0
                elif corruption == "partition_coverage":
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
