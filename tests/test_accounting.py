"""Acceptance tests for spec 001; timestamps are supplied, never slept for."""

import unittest
from dataclasses import FrozenInstanceError
from itertools import permutations

from ctr_platform.accounting import (
    Deadline,
    Observation,
    ScoreIdentity,
    reconcile,
)


class AccountingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.identity = ScoreIdentity("run-1", "event-1", "bundle-1")
        self.deadline = Deadline(emitted_at_ns=1_000, ttl_ns=100)

    def score(self, at_ns: int, probability: float = 0.2) -> Observation:
        return Observation(self.identity, self.deadline, at_ns, "scored", probability)

    def expiry(self, at_ns: int = 1_100) -> Observation:
        return Observation(self.identity, self.deadline, at_ns, "expired")

    def test_identity_requires_nonblank_strings(self) -> None:
        for field in range(3):
            for invalid in ("", "  ", None, 12):
                with self.subTest(field=field, invalid=invalid):
                    fields = ["run", "event", "bundle"]
                    fields[field] = invalid
                    with self.assertRaises((TypeError, ValueError)):
                        ScoreIdentity(*fields)

    def test_records_are_immutable(self) -> None:
        for record, field, replacement in (
            (self.identity, "event_id", "changed"),
            (self.deadline, "ttl_ns", 999),
            (self.score(1_050), "probability", 0.8),
            (reconcile(self.identity, self.deadline, []), "state", "scored"),
        ):
            with self.subTest(record=type(record).__name__):
                with self.assertRaises(FrozenInstanceError):
                    setattr(record, field, replacement)

    def test_deadline_requires_integer_time_and_positive_ttl(self) -> None:
        for field in ("emitted_at_ns", "ttl_ns"):
            for invalid in (True, False, 1.5, "10", None, -1):
                with self.subTest(field=field, invalid=invalid):
                    values = {"emitted_at_ns": 1_000, "ttl_ns": 100}
                    values[field] = invalid
                    with self.assertRaises((TypeError, ValueError)):
                        Deadline(**values)
        with self.assertRaises(ValueError):
            Deadline(0, 0)
        self.assertEqual(Deadline(0, 1).expires_at_ns, 1)

    def test_remaining_budget_uses_original_emission(self) -> None:
        self.assertEqual(self.deadline.expires_at_ns, 1_100)
        self.assertEqual(self.deadline.remaining_ns(1_000), 100)
        self.assertEqual(self.deadline.remaining_ns(1_060), 40)
        self.assertEqual(self.deadline.remaining_ns(1_100), 0)
        self.assertEqual(self.deadline.remaining_ns(1_150), 0)
        self.assertEqual(self.deadline.ttl_ns, 100)

    def test_remaining_budget_rejects_wrong_clock_values(self) -> None:
        for invalid in (999, -1, True, 1_050.0):
            with self.subTest(invalid=invalid):
                with self.assertRaises((TypeError, ValueError)):
                    self.deadline.remaining_ns(invalid)

    def test_score_boundary_is_inclusive(self) -> None:
        for at_ns, expected in ((1_099, True), (1_100, True), (1_101, False)):
            with self.subTest(at_ns=at_ns):
                result = reconcile(self.identity, self.deadline, [self.score(at_ns)])
                self.assertEqual(result.state, "scored")
                self.assertEqual(result.on_time, expected)
                self.assertEqual(result.first_score_at_ns, at_ns)

    def test_no_observations_remain_pending(self) -> None:
        result = reconcile(self.identity, self.deadline, [])
        self.assertEqual(result.state, "pending")
        self.assertIsNone(result.first_score_at_ns)
        self.assertFalse(result.on_time)
        self.assertEqual(result.duplicate_scores, 0)
        self.assertEqual(result.expired_attempts, 0)
        self.assertFalse(result.mixed_outcomes)

    def test_expiry_only_is_accounted_but_not_successful(self) -> None:
        result = reconcile(self.identity, self.deadline, [self.expiry(), self.expiry()])
        self.assertEqual(result.state, "expired")
        self.assertFalse(result.on_time)
        self.assertIsNone(result.first_score_at_ns)
        self.assertEqual(result.expired_attempts, 2)
        self.assertEqual(result.duplicate_scores, 0)

    def test_duplicate_scores_are_not_extra_completions(self) -> None:
        result = reconcile(self.identity, self.deadline, [self.score(1_050)] * 3)
        self.assertEqual(result.state, "scored")
        self.assertEqual(result.duplicate_scores, 2)
        self.assertEqual(result.first_score_at_ns, 1_050)

    def test_success_survives_expiry_after_replay(self) -> None:
        result = reconcile(self.identity, self.deadline, [self.score(1_090), self.expiry(1_150)])
        self.assertEqual(result.state, "scored")
        self.assertTrue(result.on_time)
        self.assertTrue(result.mixed_outcomes)
        self.assertEqual(result.expired_attempts, 1)

    def test_score_after_expiry_is_completed_but_still_late(self) -> None:
        result = reconcile(self.identity, self.deadline, [self.expiry(), self.score(1_110)])
        self.assertEqual(result.state, "scored")
        self.assertFalse(result.on_time)
        self.assertTrue(result.mixed_outcomes)

    def test_late_duplicates_do_not_become_timely(self) -> None:
        result = reconcile(self.identity, self.deadline, [self.score(1_150), self.score(1_110)])
        self.assertFalse(result.on_time)
        self.assertEqual(result.first_score_at_ns, 1_110)
        self.assertEqual(result.duplicate_scores, 1)

    def test_reconciliation_is_order_independent(self) -> None:
        records = (self.score(1_050), self.score(1_090), self.expiry(1_150))
        expected = reconcile(self.identity, self.deadline, records)
        for ordering in permutations(records):
            with self.subTest(ordering=ordering):
                self.assertEqual(reconcile(self.identity, self.deadline, iter(ordering)), expected)

    def test_reconciliation_rejects_wrong_run_event_or_bundle(self) -> None:
        for identity in (
            ScoreIdentity("other-run", "event-1", "bundle-1"),
            ScoreIdentity("run-1", "other-event", "bundle-1"),
            ScoreIdentity("run-1", "event-1", "other-bundle"),
        ):
            for outcome, at_ns, probability in (("scored", 1_050, 0.2), ("expired", 1_100, None)):
                with self.subTest(identity=identity, outcome=outcome):
                    observation = Observation(identity, self.deadline, at_ns, outcome, probability)
                    with self.assertRaisesRegex(ValueError, "identity"):
                        reconcile(self.identity, self.deadline, [observation])

    def test_reconciliation_rejects_deadline_reset_even_when_expiry_matches(self) -> None:
        for deadline in (Deadline(1_000, 200), Deadline(1_050, 50)):
            for outcome, at_ns, probability in (("scored", 1_075, 0.2), ("expired", 1_250, None)):
                with self.subTest(deadline=deadline, outcome=outcome):
                    observation = Observation(self.identity, deadline, at_ns, outcome, probability)
                    with self.assertRaisesRegex(ValueError, "deadline"):
                        reconcile(self.identity, self.deadline, [observation])

    def test_conflicting_probabilities_fail_instead_of_last_write_wins(self) -> None:
        for first, second in ((0.2, 0.3), (0.0, 0.1)):
            records = [self.score(1_050, first), self.score(1_090, second)]
            for ordering in (records, list(reversed(records))):
                with self.subTest(probabilities=(first, second), ordering=ordering):
                    with self.assertRaisesRegex(ValueError, "probabilit"):
                        reconcile(self.identity, self.deadline, ordering)

    def test_probability_must_be_finite_and_in_range(self) -> None:
        for invalid in (float("nan"), float("inf"), -float("inf"), -0.1, 1.1, True, None, "0.2"):
            with self.subTest(invalid=invalid):
                with self.assertRaises((TypeError, ValueError)):
                    self.score(1_050, invalid)
        for valid in (0, 0.0, 0.2, 1.0, 1):
            with self.subTest(valid=valid):
                self.assertEqual(self.score(1_050, valid).probability, valid)

    def test_observation_rejects_invalid_time_and_outcome(self) -> None:
        for at_ns in (999, True, 1_050.0):
            with self.subTest(at_ns=at_ns):
                with self.assertRaises((TypeError, ValueError)):
                    self.score(at_ns)
        with self.assertRaisesRegex(ValueError, "outcome"):
            Observation(self.identity, self.deadline, 1_050, "accepted", 0.2)

    def test_expiry_cannot_precede_deadline_or_carry_probability(self) -> None:
        with self.assertRaises(ValueError):
            self.expiry(1_099)
        with self.assertRaises(ValueError):
            Observation(self.identity, self.deadline, 1_100, "expired", 0.2)


if __name__ == "__main__":
    unittest.main()
