import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import ctr_platform.kafka as kafka
from ctr_platform.artifacts import file_sha256, write_json
from ctr_platform.kafka import TopicSet
from ctr_platform.study import build_schedule, run_study


class StudyTests(unittest.TestCase):
    def test_explicit_contrasts_are_frozen_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            del config["baseline_case"]
            config["contrasts"] = [
                {
                    "contrast_id": "batching",
                    "baseline_case": "baseline",
                    "treatment_case": "batched",
                }
            ]
            path = root / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with patch(
                "ctr_platform.study.run_experiment", return_value={"claim_valid": True}
            ) as run:
                run_study(path, root / "study")
            plan = json.loads((root / "study/plan.json").read_text())
            self.assertEqual(plan["config"]["contrasts"], config["contrasts"])
            self.assertEqual(run.call_count, 4)

    def test_invalid_contrast_refuses_output_and_experiment_side_effects(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            del config["baseline_case"]
            config["contrasts"] = [
                {"contrast_id": "bad", "baseline_case": "absent", "treatment_case": "batched"}
            ]
            path = root / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with patch("ctr_platform.study.run_experiment") as run:
                with self.assertRaises(ValueError):
                    run_study(path, root / "study")
            run.assert_not_called()
            self.assertFalse((root / "study").exists())

    def test_unjoinable_audit_writer_aborts_before_another_case_and_journals_incomplete_work(self):
        from ctr_platform.trace_io import FatalAuditCleanupError

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "config.json"
            path.write_text(json.dumps(self.config(root)), encoding="utf-8")
            with patch(
                "ctr_platform.study.run_experiment",
                side_effect=FatalAuditCleanupError("writer still alive"),
            ) as run:
                with self.assertRaises(FatalAuditCleanupError):
                    run_study(path, root / "study")
            run.assert_called_once()
            status = json.loads((root / "study/study_status.json").read_text())
            self.assertTrue(status["interrupted"])
            self.assertEqual(status["incomplete"], 4)
            self.assertFalse(status["all_evidence_valid"])
            self.assertEqual(status["interruption"]["error_type"], "FatalAuditCleanupError")

    def config(self, root):
        (root / "data.jsonl").write_text("fixture", encoding="utf-8")
        (root / "bundle").mkdir()
        return {
            "data": str(root / "data.jsonl"),
            "bundle_path": str(root / "bundle"),
            "repeats": 2,
            "random_seed": 42,
            "baseline_case": "baseline",
            "common": {
                "warmup_seconds": 1,
                "measure_seconds": 2,
                "drain_seconds": 1,
                "ttl_ms": 250,
                "max_records": 1000,
            },
            "worker_cpu_ids": [0],
            "source_cpu_ids": [1],
            "cases": [
                {"case_id": "baseline", "workers": 1, "batch_size": 1, "rate": 100},
                {"case_id": "batched", "workers": 2, "batch_size": 64, "rate": 100},
            ],
        }

    def test_schedule_is_deterministic_and_randomized_within_repeat_blocks(self):
        first = build_schedule(["baseline", "batched", "parallel"], repeats=5, seed=42)
        self.assertEqual(
            first, build_schedule(["baseline", "batched", "parallel"], repeats=5, seed=42)
        )
        for repeat in range(5):
            block = first[repeat * 3 : (repeat + 1) * 3]
            self.assertEqual(
                {item["case_id"] for item in block}, {"baseline", "batched", "parallel"}
            )
            self.assertEqual({item["repeat"] for item in block}, {repeat})
        self.assertEqual(len({item["relative_output"] for item in first}), 15)

    def test_broker_environment_path_is_validated_frozen_and_passed_to_each_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            evidence = {
                "format_version": 1,
                "bootstrap_servers": "127.0.0.1:9092",
                "image_digest": "sha256:" + "a" * 64,
                "compose_configuration": {"services": {"kafka": {}}},
                "resources": {
                    role: {
                        "cpuset_cpus": "0-3",
                        "cpu_max": "200000 100000",
                        "memory_max": "2147483648",
                    }
                    for role in ("broker", "runner")
                },
            }
            broker = root / "broker.json"
            broker.write_text(json.dumps(evidence))
            config["broker_environment_path"] = str(broker)
            config["cleanup_topics_after_run"] = False
            path = root / "config.json"
            path.write_text(json.dumps(config))
            with patch(
                "ctr_platform.study.run_experiment",
                return_value={
                    "claim_valid": True,
                    "experiment": {"broker_environment_sha256": file_sha256(broker)},
                },
            ) as run:
                run_study(path, root / "study")
            self.assertTrue(
                all(
                    call.kwargs["broker_environment_path"] == broker.resolve()
                    for call in run.call_args_list
                )
            )
            plan = json.loads((root / "study/plan.json").read_text())
            self.assertEqual(str(broker.resolve()), plan["config"]["broker_environment_path"])

    def test_changed_broker_capture_is_a_failed_scheduled_case_not_a_new_frozen_control(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            broker = root / "broker.json"
            evidence = {
                "format_version": 1,
                "bootstrap_servers": "127.0.0.1:9092",
                "image_digest": "sha256:" + "a" * 64,
                "compose_configuration": {"services": {"kafka": {}}},
                "resources": {
                    role: {
                        "cpuset_cpus": "0-3",
                        "cpu_max": "200000 100000",
                        "memory_max": "2147483648",
                    }
                    for role in ("broker", "runner")
                },
            }
            broker.write_text(json.dumps(evidence))
            initial_hash = file_sha256(broker)
            config.update(broker_environment_path=str(broker), cleanup_topics_after_run=False)
            path = root / "config.json"
            path.write_text(json.dumps(config))

            def changed_after_first_run(*_args, **_kwargs):
                broker.write_text(json.dumps({**evidence, "new_capture": True}))
                return {
                    "claim_valid": True,
                    "experiment": {"broker_environment_sha256": initial_hash},
                }

            with patch(
                "ctr_platform.study.run_experiment", side_effect=changed_after_first_run
            ) as run:
                status = run_study(path, root / "study")
            self.assertEqual(1, run.call_count)
            self.assertEqual(3, status["failed"])
            self.assertFalse(status["all_evidence_valid"])
            self.assertTrue(all("broker" in row["error"].lower() for row in status["runs"][1:]))

    def test_failed_runs_remain_in_schedule_and_do_not_hide_later_cases(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config["cases"][0]["audit_writer_mode"] = "split"
            path = root / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with patch(
                "ctr_platform.study.run_experiment",
                side_effect=[
                    {"claim_valid": True},
                    RuntimeError("injected failure"),
                    {"claim_valid": False},
                    {"claim_valid": True},
                ],
            ) as experiment:
                status = run_study(path, root / "study")
            self.assertEqual(len(status["runs"]), 4)
            self.assertEqual(status["failed"], 1)
            self.assertFalse(status["all_evidence_valid"])
            self.assertEqual(experiment.call_count, 4)
            self.assertEqual(experiment.call_args.kwargs["worker_cpu_ids"], [0])
            self.assertEqual(experiment.call_args.kwargs["measure_seconds"], 2)
            self.assertTrue(
                all(
                    call.kwargs["audit_writer_mode"]
                    == ("split" if call.kwargs["workers"] == 1 else "shared")
                    for call in experiment.call_args_list
                )
            )
            self.assertTrue((root / "study" / "plan.json").exists())
            plan = json.loads((root / "study/plan.json").read_text())
            self.assertIs(plan["config"]["stop_on_invalid_evidence"], False)

    def test_explicit_false_continues_after_invalid_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config["stop_on_invalid_evidence"] = False
            path = root / "config.json"
            path.write_text(json.dumps(config))
            with patch(
                "ctr_platform.study.run_experiment",
                side_effect=[
                    RuntimeError("injected failure"),
                    {"claim_valid": False},
                    {"claim_valid": True},
                    {"claim_valid": True},
                ],
            ) as experiment:
                status = run_study(path, root / "study")
            self.assertEqual(experiment.call_count, 4)
            self.assertEqual(status["incomplete"], 0)
            self.assertEqual(status["failed"], 1)
            self.assertFalse(status["all_evidence_valid"])
            plan = json.loads((root / "study/plan.json").read_text())
            self.assertIs(plan["config"]["stop_on_invalid_evidence"], False)

    def test_stop_policy_rejects_non_boolean_before_output_or_side_effects(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            path = root / "config.json"
            for value in (None, 0, 1, "true", [], {}):
                with self.subTest(value=value):
                    config["stop_on_invalid_evidence"] = value
                    path.write_text(json.dumps(config))
                    with (
                        patch("ctr_platform.study.run_experiment") as experiment,
                        patch("ctr_platform.study.delete_topics") as cleanup,
                        self.assertRaisesRegex(ValueError, "stop_on_invalid_evidence.*boolean"),
                    ):
                        run_study(path, root / "study")
                    experiment.assert_not_called()
                    cleanup.assert_not_called()
                    self.assertFalse((root / "study").exists())

    def test_strict_exception_is_journaled_before_campaign_stops(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config["stop_on_invalid_evidence"] = True
            path = root / "config.json"
            path.write_text(json.dumps(config))
            output = root / "study"
            writes = []

            def observed_write(destination, payload):
                if destination.name == "study_status.json":
                    journal = json.loads((output / "progress-000.json").read_text())
                    self.assertEqual(journal, payload["runs"][0])
                write_json(destination, payload)
                writes.append(destination.name)

            with (
                patch(
                    "ctr_platform.study.run_experiment",
                    side_effect=RuntimeError("controlled invalid capture"),
                ) as experiment,
                patch("ctr_platform.study.delete_topics") as cleanup,
                patch("ctr_platform.study.write_json", side_effect=observed_write),
            ):
                status = run_study(path, output)
            experiment.assert_called_once()
            cleanup.assert_not_called()
            self.assertEqual(writes, ["plan.json", "progress-000.json", "study_status.json"])
            plan = json.loads((output / "plan.json").read_text())
            self.assertIs(plan["config"]["stop_on_invalid_evidence"], True)
            self.assertEqual(len(plan["schedule"]), 4)
            self.assertEqual(status["status"], "stopped_on_invalid_evidence")
            self.assertEqual(
                status["stop"],
                {**plan["schedule"][0], "schedule_index": 0, "reason": "experiment_exception"},
            )
            self.assertEqual(status["incomplete"], 3)
            self.assertEqual(status["failed"], 1)
            self.assertFalse(status["interrupted"])
            self.assertFalse(status["all_evidence_valid"])
            self.assertEqual(status["runs"][0]["failure_stage"], "experiment")
            self.assertIn("controlled invalid capture", status["runs"][0]["error"])

    def test_strict_normal_invalid_claim_preserves_namespace_and_stops(self):
        for claim in (False, None, 1, "true", "missing"):
            with self.subTest(claim=claim), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config = self.config(root)
                config["stop_on_invalid_evidence"] = True
                path = root / "config.json"
                path.write_text(json.dumps(config))
                prefix = "experiment-0123456789abcdef"
                summary = {"experiment": {"topic_prefix": prefix}}
                if claim != "missing":
                    summary["claim_valid"] = claim
                with (
                    patch("ctr_platform.study.run_experiment", return_value=summary) as run,
                    patch("ctr_platform.study.delete_topics") as cleanup,
                ):
                    status = run_study(path, root / "study")
                run.assert_called_once()
                cleanup.assert_not_called()
                record = status["runs"][0]
                self.assertEqual(record["status"], "completed")
                self.assertEqual(
                    record["topic_cleanup"],
                    {
                        "status": "preserved",
                        "reason": "invalid_evidence_forensics",
                        "topic_prefix": prefix,
                    },
                )
                self.assertEqual(status["status"], "stopped_on_invalid_evidence")
                self.assertEqual(status["stop"]["reason"], "invalid_claim")
                self.assertEqual(status["failed"], 0)
                self.assertEqual(status["incomplete"], 3)
                self.assertFalse(status["all_evidence_valid"])
                self.assertFalse((root / "study/progress-001.json").exists())

    def test_strict_policy_continues_slo_misses_with_valid_evidence_and_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config["stop_on_invalid_evidence"] = True
            path = root / "config.json"
            path.write_text(json.dumps(config))
            prefixes = [f"experiment-{index:016x}" for index in range(4)]
            summaries = [
                {
                    "claim_valid": True,
                    "service_deadline_success": 0,
                    "scored_result_latency_ms": {"p99": None},
                    "experiment": {"topic_prefix": prefix},
                }
                for prefix in prefixes
            ]
            with (
                patch("ctr_platform.study.run_experiment", side_effect=summaries) as run,
                patch("ctr_platform.study.delete_topics") as cleanup,
            ):
                status = run_study(path, root / "study")
            self.assertEqual(run.call_count, 4)
            self.assertEqual(cleanup.call_count, 4)
            self.assertEqual(status["incomplete"], 0)
            self.assertTrue(status["all_evidence_valid"])
            self.assertNotEqual(status.get("status"), "stopped_on_invalid_evidence")
            self.assertEqual(
                [call.args[1] for call in cleanup.call_args_list],
                [TopicSet.named(prefix) for prefix in prefixes],
            )

    def test_strict_stop_retains_prior_valid_cases_and_even_last_truthy_invalid_is_not_valid(self):
        for invalid_index in (1, 3):
            with (
                self.subTest(invalid_index=invalid_index),
                tempfile.TemporaryDirectory() as temporary,
            ):
                root = Path(temporary)
                config = self.config(root)
                config["stop_on_invalid_evidence"] = True
                path = root / "config.json"
                path.write_text(json.dumps(config))
                summaries = [
                    {
                        "claim_valid": True if index < invalid_index else 1,
                        "experiment": {"topic_prefix": f"experiment-{index:016x}"},
                    }
                    for index in range(4)
                ]
                with (
                    patch("ctr_platform.study.run_experiment", side_effect=summaries) as run,
                    patch("ctr_platform.study.delete_topics") as cleanup,
                ):
                    status = run_study(path, root / "study")
                self.assertEqual(run.call_count, invalid_index + 1)
                self.assertEqual(cleanup.call_count, invalid_index)
                self.assertEqual(status["stop"]["schedule_index"], invalid_index)
                self.assertEqual(status["stop"]["reason"], "invalid_claim")
                self.assertEqual(status["incomplete"], 3 - invalid_index)
                self.assertFalse(status["all_evidence_valid"])
                self.assertEqual(
                    len(list((root / "study").glob("progress-*.json"))), invalid_index + 1
                )
                self.assertTrue(all(row["claim_valid"] is True for row in status["runs"][:-1]))

    def test_failed_stop_journal_rethrows_as_interruption_not_a_clean_policy_stop(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config["stop_on_invalid_evidence"] = True
            path = root / "config.json"
            path.write_text(json.dumps(config))

            def failed_journal(destination, payload):
                if destination.name == "progress-000.json":
                    raise OSError("controlled journal failure")
                write_json(destination, payload)

            with (
                patch(
                    "ctr_platform.study.run_experiment", return_value={"claim_valid": False}
                ) as run,
                patch("ctr_platform.study.write_json", side_effect=failed_journal),
                self.assertRaisesRegex(OSError, "controlled journal failure"),
            ):
                run_study(path, root / "study")
            run.assert_called_once()
            status = json.loads((root / "study/study_status.json").read_text())
            self.assertTrue(status["interrupted"])
            self.assertEqual(status["interruption"]["error_type"], "OSError")
            self.assertNotEqual(status.get("status"), "stopped_on_invalid_evidence")
            self.assertNotIn("stop", status)
            self.assertFalse(status["all_evidence_valid"])

    def test_strict_cleanup_failure_stops_nonfatally_before_next_case(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config["stop_on_invalid_evidence"] = True
            path = root / "config.json"
            path.write_text(json.dumps(config))
            prefix = "experiment-0123456789abcdef"
            with (
                patch(
                    "ctr_platform.study.run_experiment",
                    return_value={"claim_valid": True, "experiment": {"topic_prefix": prefix}},
                ) as run,
                patch(
                    "ctr_platform.study.delete_topics",
                    side_effect=RuntimeError("controlled deletion failure"),
                ) as cleanup,
            ):
                status = run_study(path, root / "study")
            run.assert_called_once()
            cleanup.assert_called_once_with("127.0.0.1:9092", TopicSet.named(prefix))
            self.assertEqual(status["status"], "stopped_on_invalid_evidence")
            self.assertEqual(status["stop"]["reason"], "topic_cleanup_failure")
            self.assertEqual(status["incomplete"], 3)
            self.assertEqual(status["failed"], 1)
            self.assertFalse(status["interrupted"])
            self.assertFalse(status["all_evidence_valid"])
            self.assertEqual(status["runs"][0]["failure_stage"], "topic_cleanup")
            self.assertEqual(status["runs"][0]["topic_cleanup"]["status"], "failed")
            self.assertTrue((root / "study/progress-000.json").exists())

    def test_strict_policy_does_not_downgrade_fatal_audit_cleanup(self):
        from ctr_platform.trace_io import FatalAuditCleanupError

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config["stop_on_invalid_evidence"] = True
            path = root / "config.json"
            path.write_text(json.dumps(config))
            with (
                patch(
                    "ctr_platform.study.run_experiment",
                    side_effect=FatalAuditCleanupError("controlled live actor"),
                ) as run,
                patch("ctr_platform.study.delete_topics") as cleanup,
                self.assertRaises(FatalAuditCleanupError),
            ):
                run_study(path, root / "study")
            run.assert_called_once()
            cleanup.assert_not_called()
            status = json.loads((root / "study/study_status.json").read_text())
            self.assertTrue(status["interrupted"])
            self.assertEqual(status["incomplete"], 4)
            self.assertFalse(status["all_evidence_valid"])
            self.assertEqual(status["interruption"]["error_type"], "FatalAuditCleanupError")
            self.assertNotEqual(status.get("status"), "stopped_on_invalid_evidence")

    def test_invalid_case_or_budget_fails_before_any_experiment(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            path = root / "config.json"
            for field, value in (
                ("case_id", "../escape"),
                ("workers", 0),
                ("rate", 10000000),
                ("audit_writer_mode", "untracked"),
                ("audit_buffer_bytes", 4095),
                ("source_encoding_mode", "untracked"),
                ("source_encoding_mode", None),
                ("source_encoding_mode", True),
                ("resource_monitor_mode", "untracked"),
                ("resource_monitor_mode", None),
                ("resource_monitor_mode", True),
                ("source_poll_tail_ns", False),
                ("source_poll_tail_ns", -1),
                ("source_poll_tail_ns", 1_000_001),
                ("source_poll_tail_ns", 0.0),
            ):
                changed = json.loads(json.dumps(config))
                changed["cases"][0][field] = value
                path.write_text(json.dumps(changed), encoding="utf-8")
                with (
                    patch("ctr_platform.study.run_experiment") as experiment,
                    self.assertRaises(ValueError),
                ):
                    run_study(path, root / "study")
                self.assertFalse((root / "study").exists())
                experiment.assert_not_called()

    def test_execution_controls_are_frozen_and_forwarded_for_every_case(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config["cleanup_topics_after_run"] = False
            config["cases"][1]["source_encoding_mode"] = "prepared"
            config["cases"][1]["resource_monitor_mode"] = "process"
            config["cases"][1]["source_poll_tail_ns"] = 500_000
            path = root / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with patch(
                "ctr_platform.study.run_experiment", return_value={"claim_valid": True}
            ) as experiment:
                status = run_study(path, root / "study")
            self.assertTrue(status["all_evidence_valid"])
            self.assertEqual(experiment.call_count, 4)
            self.assertTrue(
                all(
                    call.kwargs["source_encoding_mode"]
                    == ("per_record" if call.kwargs["workers"] == 1 else "prepared")
                    for call in experiment.call_args_list
                )
            )
            plan = json.loads((root / "study/plan.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [case["source_encoding_mode"] for case in plan["config"]["cases"]],
                ["per_record", "prepared"],
            )
            self.assertTrue(
                all(
                    call.kwargs["resource_monitor_mode"]
                    == ("thread" if call.kwargs["workers"] == 1 else "process")
                    for call in experiment.call_args_list
                )
            )
            self.assertEqual(
                [case["resource_monitor_mode"] for case in plan["config"]["cases"]],
                ["thread", "process"],
            )
            self.assertTrue(
                all(
                    call.kwargs["source_poll_tail_ns"]
                    == (0 if call.kwargs["workers"] == 1 else 500_000)
                    for call in experiment.call_args_list
                )
            )
            self.assertEqual(
                [case["source_poll_tail_ns"] for case in plan["config"]["cases"]],
                [0, 500_000],
            )

    def test_existing_study_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "config.json"
            path.write_text(json.dumps(self.config(root)), encoding="utf-8")
            (root / "study").mkdir()
            with self.assertRaises(FileExistsError):
                run_study(path, root / "study")

    def test_study_deletes_only_each_returned_exact_namespace_after_run_returns(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config.update({"repeats": 1, "cleanup_topics_after_run": True})
            path = root / "config.json"
            path.write_text(json.dumps(config))
            prefixes = ["experiment-0123456789abcdef", "experiment-fedcba9876543210"]
            events = []

            def experiment(*args, **kwargs):
                prefix = prefixes[len([kind for kind, _value in events if kind == "returned"])]
                events.append(("returned", prefix))
                return {"claim_valid": True, "experiment": {"topic_prefix": prefix}}

            def deleted(bootstrap, topics):
                self.assertEqual(bootstrap, "127.0.0.1:9092")
                events.append(("deleted", topics))

            with (
                patch("ctr_platform.study.run_experiment", side_effect=experiment),
                patch(
                    "ctr_platform.study.delete_topics", side_effect=deleted, create=True
                ) as cleanup,
            ):
                status = run_study(path, root / "study")
            self.assertTrue(status["all_evidence_valid"])
            self.assertEqual(cleanup.call_count, 2)
            self.assertEqual(
                events,
                [
                    ("returned", prefixes[0]),
                    ("deleted", TopicSet.named(prefixes[0])),
                    ("returned", prefixes[1]),
                    ("deleted", TopicSet.named(prefixes[1])),
                ],
            )
            self.assertTrue(
                all(record["topic_cleanup"]["status"] == "deleted" for record in status["runs"])
            )

    def test_cleanup_failure_is_retained_and_later_case_still_runs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config.update({"repeats": 1, "cleanup_topics_after_run": True})
            path = root / "config.json"
            path.write_text(json.dumps(config))
            prefixes = ["experiment-1111111111111111", "experiment-2222222222222222"]
            summaries = [
                {"claim_valid": True, "experiment": {"topic_prefix": prefix}} for prefix in prefixes
            ]
            with (
                patch("ctr_platform.study.run_experiment", side_effect=summaries) as experiment,
                patch(
                    "ctr_platform.study.delete_topics",
                    side_effect=[RuntimeError("injected deletion failure"), None],
                    create=True,
                ) as cleanup,
            ):
                status = run_study(path, root / "study")
            self.assertEqual(experiment.call_count, 2)
            self.assertEqual(status["failed"], 1)
            self.assertFalse(status["all_evidence_valid"])
            self.assertEqual(status["runs"][0]["status"], "failed")
            self.assertFalse(status["runs"][0]["claim_valid"])
            self.assertEqual(status["runs"][0]["topic_cleanup"]["status"], "failed")
            self.assertEqual(status["runs"][1]["status"], "completed")
            self.assertEqual(
                [call.args[1] for call in cleanup.call_args_list],
                [TopicSet.named(prefix) for prefix in prefixes],
            )

    def test_unsafe_prefix_is_not_permission_to_delete_another_namespace(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = self.config(root)
            config.update({"repeats": 1, "cleanup_topics_after_run": True})
            path = root / "config.json"
            path.write_text(json.dumps(config))
            good = "experiment-3333333333333333"
            with (
                patch(
                    "ctr_platform.study.run_experiment",
                    side_effect=[
                        {"claim_valid": True, "experiment": {"topic_prefix": "production"}},
                        {"claim_valid": True, "experiment": {"topic_prefix": good}},
                    ],
                ),
                patch("ctr_platform.study.delete_topics", create=True) as cleanup,
            ):
                status = run_study(path, root / "study")
            self.assertEqual(status["failed"], 1)
            cleanup.assert_called_once_with("127.0.0.1:9092", TopicSet.named(good))

    def test_admin_deletion_uses_exact_names_and_waits_every_future(self):
        topics = TopicSet.named("experiment-4444444444444444")
        names = [topics.input, topics.output, topics.dlq]
        futures = {name: Mock() for name in names}
        with patch("ctr_platform.kafka.AdminClient") as admin:
            admin.return_value.delete_topics.return_value = futures
            kafka.delete_topics("127.0.0.1:9092", topics)
        admin.return_value.delete_topics.assert_called_once_with(
            names, operation_timeout=30, request_timeout=30
        )
        admin.return_value.list_topics.assert_not_called()
        for future in futures.values():
            future.result.assert_called_once_with(timeout=30)
