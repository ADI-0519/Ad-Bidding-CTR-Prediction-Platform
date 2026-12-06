"""Prospective workload-fidelity rules, not a load-generator performance test."""

import unittest

from ctr_platform.arrival import summarize_arrivals


class ArrivalTests(unittest.TestCase):
    def periodic(self, rate=2500, duration_ns=1_000_000_000):
        return [
            (index * 1_000_000_000 // rate, index * 1_000_000_000 // rate)
            for index in range(rate * duration_ns // 1_000_000_000)
        ]

    def report(self, pairs, *, rate=2500, end=1_000_000_000):
        return summarize_arrivals(pairs, expected_rate=rate, measure_start_ns=0, measure_end_ns=end)

    def test_periodic_source_passes_exact_rate_normalized_buckets(self):
        report = self.report(self.periodic())
        self.assertTrue(report["valid"])
        self.assertEqual(
            report["counts"],
            {"scheduled": 2500, "sent": 2500, "unsent": 0, "early": 0, "outside_window": 0},
        )
        self.assertEqual(report["buckets"]["10ms"]["max_count"], 25)
        self.assertEqual(report["buckets"]["10ms"]["allowed_max_count"], 51)
        self.assertEqual(report["buckets"]["100ms"]["allowed_max_count"], 314)
        self.assertEqual(report["interarrival_ns"]["p50"], 400_000)

    def test_legitimate_close_pairs_are_reported_not_rejected_by_a_fixed_gap_floor(self):
        pairs = [
            (scheduled, sent + (300_001 if index % 2 == 0 else 0))
            for index, (scheduled, sent) in enumerate(self.periodic())
        ]
        report = self.report(pairs)
        self.assertTrue(report["valid"])
        self.assertGreater(report["short_gaps"]["below_100us_fraction"], 0.49)

    def test_lateness_threshold_is_inclusive_and_does_not_reset_timestamps(self):
        for delay, valid in ((10_000_000, True), (10_000_001, False)):
            with self.subTest(delay=delay):
                pairs = [(scheduled, sent + delay) for scheduled, sent in self.periodic(rate=10)]
                report = self.report(pairs, rate=10)
                self.assertEqual(report["valid"], valid)
                self.assertEqual(report["lateness_ns"]["p99"], delay)

    def test_rare_catchup_burst_fails_even_when_global_p99_lateness_passes(self):
        pairs = [
            (scheduled, max(sent, 20_400_000))
            for scheduled, sent in self.periodic(duration_ns=5_000_000_000)
        ]
        report = self.report(pairs, end=5_000_000_000)
        self.assertEqual(report["lateness_ns"]["p99"], 0)
        self.assertFalse(report["valid"])
        self.assertGreater(report["buckets"]["10ms"]["max_count"], 51)

    def test_hundred_ms_gate_detects_a_longer_burst_without_a_ten_ms_violation(self):
        pairs = self.periodic(duration_ns=20_000_000_000)
        pairs[:500] = [
            (scheduled, 100_000_000 + index * 200_000)
            for index, (scheduled, _sent) in enumerate(pairs[:500])
        ]
        report = self.report(pairs, end=20_000_000_000)
        self.assertEqual(report["lateness_ns"]["p99"], 0)
        self.assertLessEqual(report["buckets"]["10ms"]["max_count"], 51)
        self.assertEqual(report["buckets"]["100ms"]["max_count"], 500)
        self.assertFalse(report["valid"])

    def test_partial_tail_is_reported_separately_and_end_boundary_is_excluded(self):
        pairs = self.periodic(rate=1000, duration_ns=105_000_000)
        report = self.report(pairs, rate=1000, end=105_000_000)
        self.assertTrue(report["valid"])
        self.assertEqual(report["buckets"]["100ms"]["full_bucket_count"], 1)
        self.assertEqual(
            report["buckets"]["100ms"]["trailing_partial"],
            {"duration_ns": 5_000_000, "sent_count": 5},
        )
        pairs[-1] = (pairs[-1][0], 105_000_000)
        report = self.report(pairs, rate=1000, end=105_000_000)
        self.assertFalse(report["valid"])
        self.assertEqual(report["counts"]["outside_window"], 1)

    def test_unknown_rate_short_window_and_missing_starts_never_pass(self):
        self.assertFalse(self.report(self.periodic(), rate=None)["valid"])
        short = self.report(
            self.periodic(rate=1000, duration_ns=50_000_000), rate=1000, end=50_000_000
        )
        self.assertFalse(short["valid"])
        pairs = self.periodic()
        pairs[0] = (pairs[0][0], None)
        self.assertEqual(self.report(pairs)["counts"]["unsent"], 1)
        self.assertFalse(self.report(pairs)["valid"])

    def test_early_starts_and_inconsistent_declared_rate_are_explicit(self):
        pairs = self.periodic()
        pairs[1] = (pairs[1][0], 0)
        report = self.report(pairs)
        self.assertFalse(report["valid"])
        self.assertEqual(report["counts"]["early"], 1)
        self.assertFalse(self.report(pairs, rate=5000)["valid"])

    def test_invalid_clock_or_rate_inputs_fail(self):
        for pairs, kwargs in (
            ([(0, True)], {}),
            ([(1, 2), (2, 1)], {}),
            ([], {"rate": True}),
            ([], {"end": 0}),
        ):
            with (
                self.subTest(pairs=pairs, kwargs=kwargs),
                self.assertRaises((ValueError, TypeError)),
            ):
                self.report(pairs, **kwargs)


if __name__ == "__main__":
    unittest.main()
