"""Semi-synthetic value bidding in integer micro-units, without spend state."""

from dataclasses import dataclass
from decimal import ROUND_DOWN, Context, Decimal, localcontext
from math import isfinite
from typing import Literal

MAX_MONEY_MICROS = 1_000_000_000_000


@dataclass(frozen=True, slots=True)
class BidDecision:
    bid_cpm_micros: int
    reason: Literal["bid", "no_value", "below_floor"]


def bid_from_ctr(
    probability: float,
    *,
    value_per_click_micros: int,
    max_bid_cpm_micros: int,
    floor_cpm_micros: int = 0,
) -> BidDecision:
    """Convert assumed click value to a capped CPM bid, rounding down.

    All money must use one currency. This policy neither predicts market prices
    nor enforces a campaign budget, and does not establish an optimal bid.
    """
    if isinstance(probability, bool) or not isinstance(probability, (int, float)):
        raise TypeError("probability must be an int or float, not a boolean")
    if not 0 <= probability <= 1 or not isfinite(probability):
        raise ValueError("probability must be finite and within [0, 1]")
    for name, value in (
        ("value_per_click_micros", value_per_click_micros),
        ("max_bid_cpm_micros", max_bid_cpm_micros),
        ("floor_cpm_micros", floor_cpm_micros),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be an integer number of micro-units")
        if not 0 <= value <= MAX_MONEY_MICROS:
            raise ValueError(f"{name} must be within [0, {MAX_MONEY_MICROS}]")

    # Python float's canonical decimal representation and bounded integer inputs
    # fit this precision. An isolated context avoids caller-dependent rounding.
    with localcontext(Context(prec=80, rounding=ROUND_DOWN)):
        value_cpm = Decimal(str(probability)) * 1000 * value_per_click_micros
        candidate = min(max_bid_cpm_micros, int(value_cpm.to_integral_value(rounding=ROUND_DOWN)))
    if candidate == 0:
        return BidDecision(0, "no_value")
    if candidate < floor_cpm_micros:
        return BidDecision(0, "below_floor")
    return BidDecision(candidate, "bid")
