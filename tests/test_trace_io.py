"""Audit I/O semantics and bounded probes; no throughput assertions."""

import itertools
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from ctr_platform.trace_io import (
    AUDIT_WRITER_MODES,
    AuditTrace,
    merge_audit_spools,
    validate_writer_mode,
)


class TraceIOTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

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


if __name__ == "__main__":
    unittest.main()
