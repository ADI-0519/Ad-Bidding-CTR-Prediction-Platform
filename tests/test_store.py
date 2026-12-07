"""Durable collector materialisation acceptance tests for spec 011."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ctr_platform.accounting import Deadline, ScoreIdentity
from ctr_platform.store import ResultStore
from ctr_platform.wire import ScoreResult, SourcePosition


class ResultStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "results.sqlite3"
        self.identity = ScoreIdentity("run", "event", "bundle")
        self.deadline = Deadline(1000, 100)
        self.input_position = SourcePosition("requests", 0, 7)

    def result(self, **changes):
        fields = dict(
            identity=self.identity,
            deadline=self.deadline,
            status="scored",
            source=self.input_position,
            received_at_ns=1010,
            completed_at_ns=1050,
            probability=0.2,
        )
        fields.update(changes)
        return ScoreResult(**fields)

    def position(self, offset):
        return SourcePosition("results", 1, offset)

    def test_durable_insert_reopen_and_sqlite_configuration(self):
        with ResultStore(self.path) as store:
            self.assertTrue(store.record(self.result(), self.position(0), 1099))
            self.assertEqual(1, store.count())
        with closing(sqlite3.connect(self.path)) as raw:
            self.assertEqual("wal", raw.execute("PRAGMA journal_mode").fetchone()[0])
        with ResultStore(self.path) as store:
            summary = store.summary(self.identity)
            self.assertEqual("scored", summary["state"])
            self.assertEqual(1099, summary["first_score_at_ns"])
            self.assertTrue(summary["on_time"])
            self.assertEqual(1, summary["deliveries"])

    def test_same_output_replay_preserves_original_observation(self):
        with ResultStore(self.path) as store:
            self.assertTrue(store.record(self.result(), self.position(0), 1099))
            self.assertFalse(store.record(self.result(), self.position(0), 2000))
            self.assertEqual(1, store.count())
            summary = store.summary(self.identity)
            self.assertEqual(1099, summary["first_score_at_ns"])
            self.assertTrue(summary["on_time"])
            self.assertEqual(0, summary["duplicate_scores"])

    def test_output_key_is_not_input_position_or_identity(self):
        with ResultStore(self.path) as store:
            store.record(self.result(), self.position(0), 1099)
            store.record(self.result(), self.position(1), 1101)
            summary = store.summary(self.identity)
            self.assertEqual(2, store.count())
            self.assertEqual(1, summary["duplicate_scores"])
            self.assertEqual(1099, summary["first_score_at_ns"])

    def test_payload_or_identity_conflict_at_same_output_never_overwrites(self):
        with ResultStore(self.path) as store:
            store.record(self.result(), self.position(0), 1099)
            for changed in (
                self.result(probability=0.3),
                self.result(identity=ScoreIdentity("run", "other", "bundle")),
            ):
                with self.assertRaisesRegex(ValueError, "conflict"):
                    store.record(changed, self.position(0), 1101)
            self.assertEqual(1, store.count())
            self.assertEqual(1099, store.summary(self.identity)["first_score_at_ns"])

    def test_later_expiry_cannot_erase_score_and_reopen_keeps_attempts(self):
        expiry = self.result(
            status="expired", completed_at_ns=1100, probability=None, reason="deadline"
        )
        with ResultStore(self.path) as store:
            store.record(self.result(), self.position(0), 1099)
            store.record(expiry, self.position(1), 1200)
        with ResultStore(self.path) as store:
            summary = store.summary(self.identity)
            self.assertEqual("scored", summary["state"])
            self.assertTrue(summary["on_time"])
            self.assertEqual(1, summary["expired_attempts"])
            self.assertEqual(2, summary["deliveries"])
            self.assertTrue(summary["mixed_outcomes"])

    def test_conflicting_probabilities_raise_on_summary_but_both_retained(self):
        with ResultStore(self.path) as store:
            store.record(self.result(), self.position(0), 1099)
            store.record(self.result(probability=0.3), self.position(1), 1100)
            with self.assertRaisesRegex(ValueError, "conflicting probabilities"):
                store.summary(self.identity)
            self.assertEqual(2, store.count())

    def test_invalid_only_and_pending_are_not_scores(self):
        invalid = self.result(status="invalid", probability=None, reason="invalid_features")
        with ResultStore(self.path) as store:
            self.assertEqual("pending", store.summary(self.identity)["state"])
            store.record(invalid, self.position(0), 1099)
            summary = store.summary(self.identity)
            self.assertEqual("invalid", summary["state"])
            self.assertEqual(1, summary["invalid_attempts"])
            self.assertFalse(summary["on_time"])
            self.assertIsNone(summary["first_score_at_ns"])

    def test_deadline_mismatch_even_invalid_attempts_is_not_hidden(self):
        invalid = self.result(
            status="invalid",
            probability=None,
            reason="invalid_features",
            deadline=Deadline(1000, 200),
        )
        with ResultStore(self.path) as store:
            store.record(self.result(), self.position(0), 1099)
            store.record(invalid, self.position(1), 1100)
            with self.assertRaisesRegex(ValueError, "deadline"):
                store.summary(self.identity)
            self.assertEqual(2, store.count())

    def test_invalid_collector_times_fail_before_insertion(self):
        invalid = self.result(status="invalid", probability=None, reason="invalid_features")
        with ResultStore(self.path) as store:
            for result in (self.result(), invalid):
                for observed in (True, 1049, 1.5, 2**63):
                    with (
                        self.subTest(status=result.status, observed=observed),
                        self.assertRaises((TypeError, ValueError)),
                    ):
                        store.record(result, self.position(0), observed)
            self.assertEqual(0, store.count())


if __name__ == "__main__":
    unittest.main()
