"""Semi-synthetic value-policy acceptance, with exact integer money boundaries."""

import unittest
from dataclasses import FrozenInstanceError
from decimal import localcontext

from ctr_platform.bidding import bid_from_ctr


class BiddingTests(unittest.TestCase):
    def bid(self, probability=0.01, **kwargs):
        options = {"value_per_click_micros": 1_000_000, "max_bid_cpm_micros": 1_000_000_000}
        options.update(kwargs)
        return bid_from_ctr(probability, **options)

    def test_cpm_units_are_one_thousand_expected_click_values(self) -> None:
        decision = self.bid()
        self.assertEqual(decision.bid_cpm_micros, 10_000_000)
        self.assertEqual(decision.reason, "bid")

    def test_fractional_micro_units_are_rounded_down(self) -> None:
        decision = self.bid(0.1234567, value_per_click_micros=1)
        self.assertEqual(decision.bid_cpm_micros, 123)
        self.assertEqual(
            self.bid(0.0009999999999999999, value_per_click_micros=1).bid_cpm_micros, 0
        )

    def test_cap_is_applied_before_floor(self) -> None:
        self.assertEqual(self.bid(max_bid_cpm_micros=500).bid_cpm_micros, 500)
        decision = self.bid(max_bid_cpm_micros=500, floor_cpm_micros=501)
        self.assertEqual((decision.bid_cpm_micros, decision.reason), (0, "below_floor"))

    def test_floor_equality_is_accepted_without_raising_low_bids(self) -> None:
        accepted = self.bid(0.01, value_per_click_micros=1, floor_cpm_micros=10)
        rejected = self.bid(0.01, value_per_click_micros=1, floor_cpm_micros=11)
        self.assertEqual((accepted.bid_cpm_micros, accepted.reason), (10, "bid"))
        self.assertEqual((rejected.bid_cpm_micros, rejected.reason), (0, "below_floor"))

    def test_zero_probability_value_or_cap_gives_no_value(self) -> None:
        for probability, options in (
            (0, {}),
            (0.01, {"value_per_click_micros": 0}),
            (0.01, {"max_bid_cpm_micros": 0}),
        ):
            with self.subTest(probability=probability, options=options):
                decision = self.bid(probability, **options)
                self.assertEqual((decision.bid_cpm_micros, decision.reason), (0, "no_value"))

    def test_probability_validation(self) -> None:
        for invalid in (True, None, "0.1", -0.1, 1.1, float("nan"), float("inf")):
            with self.subTest(invalid=invalid), self.assertRaises((TypeError, ValueError)):
                self.bid(invalid)
        self.assertEqual(self.bid(1, value_per_click_micros=1).bid_cpm_micros, 1000)

    def test_monetary_validation_for_every_input(self) -> None:
        for name in ("value_per_click_micros", "max_bid_cpm_micros", "floor_cpm_micros"):
            for invalid in (True, False, 1.5, 1.0, "10", None, -1, 1_000_000_000_001):
                with (
                    self.subTest(name=name, invalid=invalid),
                    self.assertRaises((TypeError, ValueError)),
                ):
                    self.bid(**{name: invalid})

    def test_large_valid_money_is_precise_and_context_independent(self) -> None:
        with localcontext() as context:
            context.prec = 3
            decision = self.bid(
                0.00012345678901234567,
                value_per_click_micros=1_000_000_000_000,
                max_bid_cpm_micros=1_000_000_000_000,
            )
        self.assertEqual(decision.bid_cpm_micros, 123_456_789_012)

    def test_result_is_immutable(self) -> None:
        decision = self.bid()
        with self.assertRaises(FrozenInstanceError):
            decision.bid_cpm_micros = 99


if __name__ == "__main__":
    unittest.main()
