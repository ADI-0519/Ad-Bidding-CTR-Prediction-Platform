"""Audit I/O semantics and bounded probes; no throughput assertions."""

import itertools
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ctr_platform.trace_io import (
    AUDIT_WRITER_MODES,
    AuditTrace,
    FatalAuditCleanupError,
    _serialize_record,
    merge_audit_spools,
    validate_writer_mode,
)


class TraceIOTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_deferred_finalize_seals_before_merge_without_waiving_conservation(self):
        with AuditTrace(self.root, mode="queued", defer_finalize=True) as audit:
            audit.write("source", "source", {"event_id": "one"})
            audit.write("collector", "result", {"event_id": "one"})
        self.assertTrue(audit.summary()["capture_sealed"])
        self.assertFalse(audit.summary()["capture_complete"])
        self.assertFalse((self.root / "observations.jsonl").exists())
        self.assertEqual(audit.summary()["queue"]["pending_records"], 0)
        audit.seal()  # Repeated shutdown is safe, not a second merge.
        audit.finalize()
        self.assertTrue(audit.summary()["capture_complete"])
        self.assertEqual(
            (self.root / "observations.jsonl").read_bytes(),
            (self.root / "source-observations.jsonl").read_bytes()
            + (self.root / "collector-observations.jsonl").read_bytes(),
        )
        audit.finalize()

    def test_deferred_finalize_preserves_original_interrupt_and_cannot_retry_merge(self):
        with AuditTrace(self.root, mode="split", defer_finalize=True) as audit:
            audit.write("source", "source", {"event_id": "one"})
        interrupt = KeyboardInterrupt("controlled merge interruption")
        with patch("ctr_platform.trace_io.merge_audit_spools", side_effect=interrupt) as merge:
            with self.assertRaises(KeyboardInterrupt) as raised:
                audit.finalize()
            self.assertIs(raised.exception, interrupt)
            with self.assertRaisesRegex(RuntimeError, "healthy sealed"):
                audit.finalize()
            merge.assert_called_once()
        self.assertFalse(audit.summary()["capture_complete"])
        self.assertTrue((self.root / "source-observations.jsonl").exists())

    def test_metadata_fatal_promotes_ordinary_merge_error_without_masking_original_fatal(self):
        for index, original in enumerate(
            (OSError("merge failed"), KeyboardInterrupt("merge interrupted"))
        ):
            directory = self.root / str(index)
            with AuditTrace(directory, mode="split", defer_finalize=True) as audit:
                audit.write("source", "source", {"event_id": "one"})
            fatal = KeyboardInterrupt("metadata interrupted")
            with (
                self.subTest(original=type(original).__name__),
                patch("ctr_platform.trace_io.merge_audit_spools", side_effect=original),
                patch("ctr_platform.trace_io.write_json", side_effect=fatal),
            ):
                with self.assertRaises(KeyboardInterrupt) as raised:
                    audit.finalize()
                if isinstance(original, Exception):
                    self.assertIs(raised.exception, fatal)
                    self.assertIs(fatal.__cause__, original)
                else:
                    self.assertIs(raised.exception, original)
                self.assertFalse(audit.summary()["capture_complete"])

    def test_metadata_fatal_during_seal_promotes_application_error_and_preserves_fatal(self):
        for index, original in enumerate(
            (ValueError("application failed"), KeyboardInterrupt("application interrupted"))
        ):
            fatal = KeyboardInterrupt("seal metadata interrupted")
            with self.subTest(original=type(original).__name__):
                with self.assertRaises(KeyboardInterrupt) as raised:
                    with AuditTrace(self.root / str(index), mode="split") as audit:
                        audit.write("source", "source", {"event_id": "one"})
                        with patch("ctr_platform.trace_io.write_json", side_effect=fatal):
                            audit.seal(exception=original)
                        raise original
                if isinstance(original, Exception):
                    self.assertIs(raised.exception, fatal)
                    self.assertIs(fatal.__cause__, original)
                else:
                    self.assertIs(raised.exception, original)

    def test_both_modes_preserve_every_record_with_bounded_per_role_probe_counts(self):
        expected = [
            {"kind": "source", "event_id": "one", "sent_monotonic_ns": 10},
            {"kind": "input_ack", "event_id": "one", "acked_monotonic_ns": 20},
            {"kind": "result", "observed_monotonic_ns": 30, "payload_b64": "e30="},
        ]
        for mode in AUDIT_WRITER_MODES:
            with self.subTest(mode=mode):
                directory = self.root / mode
                directory.mkdir()
                clock = itertools.count(0, 10)
                with AuditTrace(
                    directory, mode=mode, clock_ns=lambda clock=clock: next(clock)
                ) as audit:
                    for row in expected[:2]:
                        audit.write(
                            "source",
                            row["kind"],
                            {key: value for key, value in row.items() if key != "kind"},
                        )
                    audit.write(
                        "collector",
                        "result",
                        {key: value for key, value in expected[2].items() if key != "kind"},
                    )
                rows = [
                    json.loads(line)
                    for line in (directory / "observations.jsonl").read_text().splitlines()
                ]
                self.assertEqual(rows, expected)
                report = audit.summary()
                self.assertTrue(report["capture_complete"])
                self.assertEqual(report["roles"]["source"]["records"], 2)
                self.assertEqual(report["roles"]["collector"]["records"], 1)
                for role, count in (("source", 2), ("collector", 1)):
                    for stage in ("lock_wait", "format", "write"):
                        self.assertEqual(report["roles"][role]["spans"][stage]["count"], count)
                if mode == "split":
                    self.assertTrue((directory / "source-observations.jsonl").exists())
                    self.assertTrue((directory / "collector-observations.jsonl").exists())
                    self.assertGreater(report["merge"]["bytes_copied"], 0)

    def test_split_capture_from_two_real_threads_keeps_both_owned_streams(self):
        with AuditTrace(self.root, mode="split") as audit:
            errors = []

            def collect():
                try:
                    for index in range(100):
                        audit.write("collector", "result", {"index": index})
                except Exception as error:
                    errors.append(error)

            thread = threading.Thread(target=collect)
            thread.start()
            for index in range(100):
                audit.write("source", "source", {"index": index})
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
        rows = [
            json.loads(line) for line in (self.root / "observations.jsonl").read_text().splitlines()
        ]
        self.assertEqual(len(rows), 200)
        self.assertEqual(
            [row["index"] for row in rows if row["kind"] == "result"], list(range(100))
        )
        for role in ("source", "collector"):
            self.assertTrue(
                all(
                    len(span["top"]) <= 8
                    for span in audit.summary()["roles"][role]["spans"].values()
                )
            )

    def test_failed_split_capture_keeps_spools_and_never_claims_a_complete_merge(self):
        with self.assertRaisesRegex(RuntimeError, "controlled capture failure"):
            with AuditTrace(self.root, mode="split") as audit:
                audit.write("source", "source", {"event_id": "one"})
                raise RuntimeError("controlled capture failure")
        self.assertTrue((self.root / "source-observations.jsonl").exists())
        self.assertFalse((self.root / "observations.jsonl").exists())
        self.assertFalse(audit.summary()["capture_complete"])

    def test_two_first_writers_cannot_both_claim_the_same_role(self):
        for mode in AUDIT_WRITER_MODES:
            with self.subTest(mode=mode):
                directory = self.root / mode
                barrier = threading.Barrier(2)
                succeeded, rejected = [], []
                with self.assertRaisesRegex(RuntimeError, "audit capture incomplete"):
                    with AuditTrace(directory, mode=mode) as audit:

                        def write(
                            index,
                            barrier=barrier,
                            audit=audit,
                            succeeded=succeeded,
                            rejected=rejected,
                        ):
                            barrier.wait(timeout=2)
                            try:
                                audit.write("source", "source", {"index": index})
                                succeeded.append(index)
                            except RuntimeError as error:
                                rejected.append(str(error))

                        threads = [
                            threading.Thread(target=write, args=(index,)) for index in range(2)
                        ]
                        for thread in threads:
                            thread.start()
                        for thread in threads:
                            thread.join(timeout=2)
                        self.assertFalse(any(thread.is_alive() for thread in threads))
                        self.assertEqual(len(succeeded), 1)
                        self.assertEqual(len(rejected), 1)
                        self.assertIn("multiple writing threads", rejected[0])

    def test_format_failure_is_visible_and_capture_cannot_silently_pass(self):
        with self.assertRaisesRegex(ValueError, "controlled encoding failure"):
            with AuditTrace(self.root, mode="split") as audit:
                with patch(
                    "ctr_platform.trace_io._serialize_record",
                    side_effect=ValueError("controlled encoding failure"),
                ):
                    audit.write("source", "source", {"event_id": "one"})
        self.assertFalse(audit.summary()["capture_complete"])
        self.assertTrue(audit.summary()["errors"])

    def test_merge_refuses_overwrite_and_preserves_original_inputs(self):
        source, collector, output = [self.root / name for name in ("source", "collector", "final")]
        source.write_bytes(b"source\n")
        collector.write_bytes(b"collector\n")
        output.write_bytes(b"previous evidence\n")
        with self.assertRaises(FileExistsError):
            merge_audit_spools(source, collector, output)
        self.assertEqual(output.read_bytes(), b"previous evidence\n")
        self.assertEqual(source.read_bytes(), b"source\n")

    def test_caught_collector_write_failure_still_invalidates_complete_capture(self):
        with self.assertRaisesRegex(RuntimeError, "audit capture incomplete"):
            with AuditTrace(self.root, mode="split") as audit:
                stream = audit._streams["collector"]

                class BrokenWrite:
                    def write(self, _payload):
                        raise OSError("controlled audit disk failure")

                    def close(self):
                        stream.close()

                audit._streams["collector"] = BrokenWrite()
                with self.assertRaisesRegex(OSError, "disk failure"):
                    audit.write("collector", "result", {"event_id": "one"})
        self.assertFalse(audit.summary()["capture_complete"])
        self.assertFalse((self.root / "observations.jsonl").exists())

    def test_merge_failure_is_reported_with_preserved_spools(self):
        with self.assertRaisesRegex(RuntimeError, "merge"):
            with patch(
                "ctr_platform.trace_io.merge_audit_spools",
                side_effect=OSError("controlled merge failure"),
            ):
                with AuditTrace(self.root, mode="split") as audit:
                    audit.write("source", "source", {"event_id": "one"})
        self.assertFalse(audit.summary()["capture_complete"])
        self.assertTrue((self.root / "source-observations.jsonl").exists())
        self.assertTrue((self.root / "collector-observations.jsonl").exists())

    def test_mode_validation_is_explicit_and_preexisting_capture_is_not_reused(self):
        for mode in AUDIT_WRITER_MODES:
            self.assertEqual(validate_writer_mode(mode), mode)
        for invalid in (None, True, "", "async", 1):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_writer_mode(invalid)
        (self.root / "observations.jsonl").write_text("previous evidence")
        with self.assertRaises(FileExistsError):
            with AuditTrace(self.root, mode="shared"):
                pass


class QueuedAuditTests(unittest.TestCase):
    """Blocked I/O is a deterministic fault fixture, not a disk benchmark."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def block_source(self, audit):
        entered, release, closed = threading.Event(), threading.Event(), threading.Event()
        stream = audit._streams["source"]

        class Blocked:
            def write(self, payload):
                entered.set()
                if not release.wait(timeout=3):
                    raise RuntimeError("test watchdog: blocked writer not released")
                return stream.write(payload)

            def close(self):
                closed.set()
                stream.close()

        audit._streams["source"] = Blocked()
        return entered, release, closed

    def test_queue_successful_drain_preserves_every_frame(self):
        with AuditTrace(self.root, mode="queued") as audit:
            for index in range(100):
                audit.write("source", "source", {"index": index})
                audit.write("collector", "result", {"index": index})
        rows = [
            json.loads(line) for line in (self.root / "observations.jsonl").read_text().splitlines()
        ]
        self.assertEqual(len(rows), 200)
        self.assertTrue(audit.summary()["capture_complete"])
        queue = audit.summary()["queue"]
        self.assertEqual(queue["accepted_records"], 200)
        self.assertEqual(queue["written_records"], 200)
        self.assertEqual(queue["pending_records"], 0)
        self.assertEqual(queue["rejected_records"], 0)
        self.assertLessEqual(queue["peak_pending_bytes"], 8_388_608)

    def test_queue_inflight_record_keeps_capacity_and_second_record_fails_fast(self):
        with self.assertRaisesRegex(RuntimeError, "capacity|incomplete"):
            with AuditTrace(self.root, mode="queued", max_pending_records=1) as audit:
                entered, release, _closed = self.block_source(audit)
                try:
                    audit.write("source", "source", {"index": 1})
                    self.assertTrue(entered.wait(timeout=2))
                    self.assertEqual(audit.summary()["queue"]["pending_records"], 1)
                    with self.assertRaisesRegex(RuntimeError, "capacity"):
                        audit.write("source", "source", {"index": 2})
                finally:
                    release.set()
        self.assertFalse(audit.summary()["capture_complete"])
        self.assertEqual(audit.summary()["queue"]["rejected_records"], 1)
        self.assertFalse(audit._writer_thread.is_alive())

    def test_queue_byte_cap_includes_inflight_not_just_waiting_deque(self):
        frame_bytes = len(_serialize_record("source", {"index": 1}))
        with self.assertRaisesRegex(RuntimeError, "capacity|incomplete"):
            with AuditTrace(
                self.root,
                mode="queued",
                max_pending_bytes=2 * frame_bytes - 1,
                max_frame_bytes=frame_bytes,
                max_pending_records=10,
            ) as audit:
                entered, release, _closed = self.block_source(audit)
                try:
                    audit.write("source", "source", {"index": 1})
                    self.assertTrue(entered.wait(timeout=2))
                    with self.assertRaisesRegex(RuntimeError, "capacity"):
                        audit.write("source", "source", {"index": 2})
                finally:
                    release.set()
        self.assertLessEqual(audit.summary()["queue"]["peak_pending_bytes"], 2 * frame_bytes - 1)

    def test_queue_unjoinable_actor_is_fatal_and_foreground_does_not_close_stream(self):
        from ctr_platform.trace_io import FatalAuditCleanupError

        audit = AuditTrace(self.root, mode="queued", drain_timeout_s=0.02)
        release = None
        try:
            with self.assertRaises(FatalAuditCleanupError):
                with audit:
                    entered, release, closed = self.block_source(audit)
                    audit.write("source", "source", {"index": 1})
                    self.assertTrue(entered.wait(timeout=2))
            self.assertFalse(closed.is_set())
            self.assertFalse(audit.summary()["capture_complete"])
        finally:
            if release is not None:
                release.set()
            audit._writer_thread.join(timeout=2)
            self.assertFalse(audit._writer_thread.is_alive())

    def test_queue_writer_failure_is_sticky_and_unwritten_frames_are_not_zeroed(self):
        with self.assertRaisesRegex(RuntimeError, "audit capture incomplete"):
            with AuditTrace(self.root, mode="queued") as audit:
                stream = audit._streams["source"]

                class Broken:
                    def write(self, _payload):
                        raise OSError("controlled queued writer failure")

                    def close(self):
                        stream.close()

                audit._streams["source"] = Broken()
                audit.write("source", "source", {"index": 1})
                self.assertTrue(audit._writer_done.wait(timeout=2))
                with self.assertRaisesRegex(RuntimeError, "sticky"):
                    audit.write("source", "source", {"index": 2})
        queue = audit.summary()["queue"]
        self.assertEqual(queue["accepted_records"], 1)
        self.assertEqual(queue["written_records"], 0)
        self.assertEqual(queue["pending_records"], 1)
        self.assertEqual(queue["rejected_records"], 1)
        self.assertFalse(audit.summary()["capture_complete"])

    def test_queue_frame_limit_fails_visibly_without_accepting_the_record(self):
        with self.assertRaisesRegex(RuntimeError, "audit capture incomplete"):
            with AuditTrace(self.root, mode="queued", max_frame_bytes=64) as audit:
                with self.assertRaisesRegex(RuntimeError, "frame.*capacity"):
                    audit.write("source", "source", {"large": "x" * 128})
        queue = audit.summary()["queue"]
        self.assertEqual(queue["accepted_records"], 0)
        self.assertEqual(queue["rejected_records"], 1)
        self.assertFalse(audit.summary()["capture_complete"])

    def test_queue_startup_failure_cannot_launch_a_second_actor_on_the_same_object(self):
        audit = AuditTrace(self.root, mode="queued")
        with (
            patch.object(
                audit, "_open_streams", side_effect=OSError("controlled startup failure")
            ) as opened,
            patch.object(audit, "_publish_metadata"),
        ):
            with self.assertRaisesRegex(RuntimeError, "startup failed"):
                audit.__enter__()
            first_actor = audit._writer_thread
            self.assertFalse(first_actor.is_alive())
            with self.assertRaises(FileExistsError):
                audit.__enter__()
        self.assertIs(audit._writer_thread, first_actor)
        self.assertEqual(opened.call_count, 1)
        self.assertFalse(audit.summary()["capture_complete"])

    def test_queue_hard_limits_cannot_be_disabled_or_widened_before_actor_start(self):
        for options in (
            {"max_pending_bytes": 0},
            {"max_pending_bytes": 8_388_609},
            {"max_pending_records": True},
            {"max_pending_records": 8193},
            {"max_frame_bytes": 2_097_153},
            {"max_pending_bytes": 64, "max_frame_bytes": 128},
            {"drain_timeout_s": 0},
            {"drain_timeout_s": float("nan")},
            {"drain_timeout_s": 11},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                AuditTrace(self.root, mode="queued", **options)
        self.assertEqual(list(self.root.iterdir()), [])


class WriterTimeoutDiagnosticsTests(unittest.TestCase):
    """Fault snapshots locate controlled waits; they are not load/deadlock evidence."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def reap(self, audit, release):
        release.set()
        audit._writer_thread.join(timeout=2)
        self.assertFalse(audit._writer_thread.is_alive())

    def blocked_write(self, directory=None):
        audit = AuditTrace(directory or self.root, mode="queued", drain_timeout_s=0.01)
        audit.__enter__()
        entered, release, closed = QueuedAuditTests.block_source(self, audit)
        self.addCleanup(self.reap, audit, release)
        audit.write("source", "source", {"secret": "payload-must-not-enter-stack-evidence"})
        self.assertTrue(entered.wait(timeout=2))
        return audit, closed

    def test_blocked_write_timeout_captures_exact_writer_without_locals_or_source(self):
        audit, closed = self.blocked_write()
        with self.assertRaisesRegex(FatalAuditCleanupError, "cannot be joined"):
            audit.seal()
        report = audit.summary()
        snapshot = report["writer_timeout_diagnostic"]
        self.assertEqual(snapshot["phase"], "drain")
        self.assertEqual(snapshot["status"], "captured")
        self.assertEqual(snapshot["writer_ident"], audit._writer_thread.ident)
        self.assertEqual(snapshot["writer_native_id"], audit._writer_thread.native_id)
        self.assertIsInstance(snapshot["observed_monotonic_ns"], int)
        self.assertGreater(snapshot["observed_monotonic_ns"], 0)
        self.assertIn("non-atomic", snapshot["scope"])
        self.assertLessEqual(len(snapshot["frames"]), 16)
        self.assertTrue(
            all(set(frame) == {"filename", "function", "lineno"} for frame in snapshot["frames"])
        )
        names = {frame["function"] for frame in snapshot["frames"]}
        self.assertTrue({"write", "_persist", "_run_writer"} <= names)
        self.assertNotIn("payload-must-not-enter-stack-evidence", json.dumps(snapshot))
        self.assertFalse(report["capture_complete"])
        self.assertFalse(report["capture_sealed"])
        self.assertTrue(report["queue"]["fatal_cleanup_timeout"])
        self.assertFalse(closed.is_set())
        saved = json.loads((self.root / "audit_io.json").read_text())
        self.assertEqual(saved["writer_timeout_diagnostic"], snapshot)

    def test_wait_after_persistence_has_accounting_stack_not_active_write(self):
        audit = AuditTrace(self.root, mode="queued", drain_timeout_s=0.01)
        audit.__enter__()
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(self.reap, audit, release)
        persist = audit._persist

        def blocked_accounting(role, kind, encoded):
            persist(role, kind, encoded)
            entered.set()
            if not release.wait(timeout=3):
                raise RuntimeError("test accounting watchdog expired")

        with patch.object(audit, "_persist", side_effect=blocked_accounting):
            audit.write("source", "source", {"index": 1})
            self.assertTrue(entered.wait(timeout=2))
            with self.assertRaises(FatalAuditCleanupError):
                audit.seal()
        report = audit.summary()
        names = {frame["function"] for frame in report["writer_timeout_diagnostic"]["frames"]}
        self.assertIn("blocked_accounting", names)
        self.assertIn("_run_writer", names)
        self.assertNotIn("_persist", names)
        self.assertNotIn("write", names)
        self.assertEqual(report["roles"]["source"]["records"], 1)
        self.assertEqual(report["queue"]["written_records"], 0)
        self.assertEqual(report["queue"]["pending_records"], 1)

    def test_startup_timeout_captures_owned_open_stack_without_waiting_production_bound(self):
        audit = AuditTrace(self.root, mode="queued")
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(self.reap, audit, release)
        open_streams = audit._open_streams

        def blocked_open():
            entered.set()
            if not release.wait(timeout=3):
                raise RuntimeError("test startup watchdog expired")
            open_streams()

        def timeout_after_entry(*, timeout):
            self.assertEqual(timeout, 10)
            self.assertTrue(entered.wait(timeout=2))
            return False

        with (
            patch.object(audit, "_open_streams", side_effect=blocked_open),
            patch.object(audit._writer_ready, "wait", side_effect=timeout_after_entry),
            self.assertRaisesRegex(FatalAuditCleanupError, "startup did not complete"),
        ):
            audit.__enter__()
        snapshot = audit.summary()["writer_timeout_diagnostic"]
        self.assertEqual(snapshot["phase"], "startup")
        self.assertEqual(snapshot["writer_ident"], audit._writer_thread.ident)
        self.assertIn("blocked_open", {frame["function"] for frame in snapshot["frames"]})

    def test_missing_or_failed_snapshot_never_replaces_fatal_cleanup(self):
        for index, failure in enumerate(
            (None, OSError("private message"), KeyboardInterrupt("private message"))
        ):
            with self.subTest(failure=type(failure).__name__):
                audit, _closed = self.blocked_write(self.root / str(index))
                options = {"return_value": {}} if failure is None else {"side_effect": failure}
                with (
                    patch("sys._current_frames", **options) as snapshotter,
                    self.assertRaisesRegex(FatalAuditCleanupError, "cannot be joined"),
                ):
                    audit.seal()
                snapshotter.assert_called_once()
                snapshot = audit.summary()["writer_timeout_diagnostic"]
                self.assertEqual(
                    snapshot["status"], "missing" if failure is None else "unavailable"
                )
                self.assertEqual(snapshot["frames"], [])
                self.assertNotIn("private message", json.dumps(snapshot))
                if failure is not None:
                    self.assertEqual(snapshot["error_type"], type(failure).__name__)

    def test_existing_interrupt_identity_survives_snapshot_and_reporting_interrupts(self):
        audit, _closed = self.blocked_write()
        primary = KeyboardInterrupt("original interruption")
        with (
            patch("sys._current_frames", side_effect=KeyboardInterrupt("snapshot interruption")),
            patch(
                "ctr_platform.trace_io.write_json",
                side_effect=KeyboardInterrupt("report interruption"),
            ),
            self.assertRaises(KeyboardInterrupt) as raised,
        ):
            try:
                raise primary
            finally:
                audit.seal(exception=primary)
        self.assertIs(raised.exception, primary)
        self.assertEqual(audit.summary()["writer_timeout_diagnostic"]["status"], "unavailable")

    def test_established_cleanup_fatal_is_not_replaced_by_reporting_interrupt(self):
        audit, _closed = self.blocked_write()
        raised = None
        with patch(
            "ctr_platform.trace_io.write_json",
            side_effect=KeyboardInterrupt("report interrupted"),
        ):
            try:
                audit.seal()
            except BaseException as error:
                raised = error
        self.assertIsInstance(raised, FatalAuditCleanupError)
        self.assertIn("cannot be joined", str(raised))

    def test_fault_stack_bounds_and_exact_thread_selection_do_not_retain_frame_objects(self):
        audit, _closed = self.blocked_write()
        frame = None
        for _index in range(20):
            frame = SimpleNamespace(
                f_code=SimpleNamespace(co_filename="p" * 2048, co_name="f" * 512),
                f_lineno=1,
                f_back=frame,
                f_locals={"secret": "excluded"},
            )
        with (
            patch(
                "sys._current_frames",
                return_value={audit._writer_thread.ident: frame, -1: object()},
            ),
            self.assertRaises(FatalAuditCleanupError),
        ):
            audit.seal()
        snapshot = audit.summary()["writer_timeout_diagnostic"]
        self.assertEqual(len(snapshot["frames"]), 16)
        self.assertTrue(snapshot["truncated"])
        self.assertTrue(
            all(
                len(item["filename"]) == 1024 and len(item["function"]) == 256
                for item in snapshot["frames"]
            )
        )
        self.assertNotIn("excluded", json.dumps(snapshot))

    def test_healthy_and_ordinary_failed_capture_have_no_stack_lookup_or_diagnostic(self):
        with patch(
            "sys._current_frames", side_effect=AssertionError("unexpected stack lookup")
        ) as lookup:
            with AuditTrace(self.root / "healthy", mode="queued") as healthy:
                healthy.write("source", "source", {"index": 1})
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                with AuditTrace(
                    self.root / "ordinary", mode="queued", max_frame_bytes=64
                ) as failed:
                    with self.assertRaisesRegex(RuntimeError, "frame.*capacity"):
                        failed.write("source", "source", {"large": "x" * 128})
            lookup.assert_not_called()
        self.assertNotIn("writer_timeout_diagnostic", healthy.summary())
        self.assertNotIn("writer_timeout_diagnostic", failed.summary())


class AuditBufferTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_capture_streams_receive_exact_buffer_size_and_report_additional_memory(self):
        original_open = Path.open
        for mode in AUDIT_WRITER_MODES:
            with self.subTest(mode=mode):
                opened = []
                directory = self.root / mode
                capture_names = (
                    {"observations.jsonl"}
                    if mode == "shared"
                    else {"source-observations.jsonl", "collector-observations.jsonl"}
                )

                def traced_open(path, *args, capture_names=capture_names, opened=opened, **kwargs):
                    if path.name in capture_names and args and args[0] == "xb":
                        opened.append(kwargs.get("buffering"))
                    return original_open(path, *args, **kwargs)

                with patch(
                    "ctr_platform.trace_io.Path.open", autospec=True, side_effect=traced_open
                ):
                    with AuditTrace(directory, mode=mode, buffer_bytes=1_048_576) as audit:
                        audit.write("source", "source", {"index": 1})
                        audit.write("collector", "result", {"index": 1})
                streams = 1 if mode == "shared" else 2
                self.assertEqual(opened, [1_048_576] * streams)
                report = audit.summary()
                self.assertEqual(report["per_stream_buffer_bytes"], 1_048_576)
                self.assertEqual(report["number_streams"], streams)
                self.assertEqual(report["maximum_total_buffer_bytes"], streams * 1_048_576)
                self.assertTrue(report["capture_complete"])

    def test_fully_closed_raw_capture_is_identical_for_explicit_small_and_large_buffers(self):
        captured = []
        for size in (8192, 1_048_576):
            directory = self.root / str(size)
            with AuditTrace(directory, mode="queued", buffer_bytes=size) as audit:
                for index in range(100):
                    audit.write("source", "source", {"index": index, "text": "unicode λ"})
                    audit.write("collector", "result", {"index": index})
            self.assertTrue(audit.summary()["capture_complete"])
            captured.append((directory / "observations.jsonl").read_bytes())
        self.assertEqual(captured[0], captured[1])

    def test_invalid_buffers_fail_before_files_or_actor_creation(self):
        from ctr_platform.trace_io import validate_audit_buffer_bytes

        for valid in (4096, 8192, 1_048_576):
            self.assertEqual(validate_audit_buffer_bytes(valid), valid)
        for invalid in (None, True, 8192.0, "8192", 4095, 1_048_577):
            with (
                self.subTest(invalid=invalid),
                patch("ctr_platform.trace_io.threading.Thread") as actor,
            ):
                with self.assertRaises(ValueError):
                    AuditTrace(self.root / "untouched", mode="queued", buffer_bytes=invalid)
                actor.assert_not_called()
                self.assertFalse((self.root / "untouched").exists())


if __name__ == "__main__":
    unittest.main()
