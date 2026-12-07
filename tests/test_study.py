import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import ctr_platform.kafka as kafka
from ctr_platform.artifacts import file_sha256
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
