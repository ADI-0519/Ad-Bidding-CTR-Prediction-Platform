"""Prospective constant-arrival controls; delivery accounting is independent."""

import math
from collections import Counter
from collections.abc import Iterable

_LATENESS_LIMIT_NS = 10_000_000
_BUCKETS = (("10ms", 10_000_000, 2, 1), ("100ms", 100_000_000, 5, 4))


def _distribution(values: list[int]) -> dict:
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "min": ordered[0] if ordered else None,
        "max": ordered[-1] if ordered else None,
        "mean": sum(ordered) / len(ordered) if ordered else None,
        **{
            f"p{percentile}": ordered[math.ceil(percentile * len(ordered) / 100) - 1]
            if ordered
            else None
            for percentile in (50, 95, 99)
        },
    }


def summarize_arrivals(
    pairs: Iterable[tuple[int, int | None]],
    *,
    expected_rate: int | None,
    measure_start_ns: int,
    measure_end_ns: int,
) -> dict:
    """Evaluate original source-initiation timestamps, never broker arrivals.

    Full fixed buckets are anchored to the half-open measured window. Partial
    tails remain visible but cannot benefit from a full-window allowance.
    """
    for name, stamp in (("measure_start_ns", measure_start_ns), ("measure_end_ns", measure_end_ns)):
        if type(stamp) is not int or stamp < 0:
            raise ValueError(f"{name} must be nonnegative integer nanoseconds")
    if measure_end_ns <= measure_start_ns:
        raise ValueError("measurement window must have positive duration")
    if expected_rate is not None and (type(expected_rate) is not int or expected_rate <= 0):
        raise ValueError("expected_rate must be a positive integer or None")

    starts: list[int] = []
    lateness: list[int] = []
    gaps: list[int] = []
    scheduled_count = early = outside = 0
    for scheduled, sent in pairs:
        if type(scheduled) is not int or not measure_start_ns <= scheduled < measure_end_ns:
            raise ValueError(
                "scheduled start must be integer nanoseconds inside the measured window"
            )
        scheduled_count += 1
        if sent is None:
            continue
        if type(sent) is not int or sent < 0:
            raise ValueError("sent start must be nonnegative integer nanoseconds or None")
        if starts and sent < starts[-1]:
            raise ValueError("source initiation timestamps must be nondecreasing")
        if starts:
            gaps.append(sent - starts[-1])
        starts.append(sent)
        lateness.append(max(0, sent - scheduled))
        early += int(sent < scheduled)
        outside += int(not measure_start_ns <= sent < measure_end_ns)

    duration = measure_end_ns - measure_start_ns
    buckets = {}
    for name, width, numerator, denominator in _BUCKETS:
        full_count, remainder = divmod(duration, width)
        counts: Counter[int] = Counter()
        tail_count = 0
        for sent in starts:
            if measure_start_ns <= sent < measure_end_ns:
                index = (sent - measure_start_ns) // width
                if index < full_count:
                    counts[index] += 1
                else:
                    tail_count += 1
        peak = max(counts.values(), default=0) if full_count else None
        target = expected_rate * width / 1e9 if expected_rate is not None else None
        divisor = denominator * 1_000_000_000
        cap = (
            (numerator * expected_rate * width + divisor - 1) // divisor + 1
            if expected_rate is not None
            else None
        )
        buckets[name] = {
            "width_ns": width,
            "full_bucket_count": full_count,
            "target_count": target,
            "max_count": peak,
            "max_count_to_target": peak / target if peak is not None and target else None,
            "allowed_max_count": cap,
            "buckets_exceeding_limit": sum(value > cap for value in counts.values())
            if cap is not None
            else None,
            "trailing_partial": {"duration_ns": remainder, "sent_count": tail_count},
        }

    latency = _distribution(lateness)
    expected_count = (
        expected_rate * duration // 1_000_000_000 if expected_rate is not None else None
    )
    checks = {
        "rate_known": expected_rate is not None,
        "scheduled_count_matches_rate": expected_count is not None
        and scheduled_count == expected_count,
        "zero_unsent": scheduled_count == len(starts),
        "zero_early": early == 0,
        "zero_outside_window": outside == 0,
        "lateness_p99_within_limit": latency["p99"] is not None
        and latency["p99"] <= _LATENESS_LIMIT_NS,
    }
    for name, bucket in buckets.items():
        checks[f"{name}_full_bucket_present"] = bucket["full_bucket_count"] > 0
        checks[f"{name}_peak_within_limit"] = (
            bucket["max_count"] is not None
            and bucket["allowed_max_count"] is not None
            and bucket["max_count"] <= bucket["allowed_max_count"]
        )
    valid = all(checks.values())
    short = sum(gap < 100_000 for gap in gaps)
    relative_short = (
        sum(gap * expected_rate * 4 < 1_000_000_000 for gap in gaps)
        if expected_rate is not None
        else None
    )
    return {
        "policy": "constant_arrival_v1",
        "status": "passed" if valid else "unknown_rate" if expected_rate is None else "failed",
        "valid": valid,
        "expected_rate_per_second": expected_rate,
        "expected_scheduled_count": expected_count,
        "counts": {
            "scheduled": scheduled_count,
            "sent": len(starts),
            "unsent": scheduled_count - len(starts),
            "early": early,
            "outside_window": outside,
        },
        "lateness_ns": latency,
        "interarrival_ns": _distribution(gaps),
        "short_gaps": {
            "below_100us_count": short,
            "below_100us_fraction": short / len(gaps) if gaps else None,
            "below_quarter_nominal_count": relative_short,
        },
        "buckets": buckets,
        "checks": checks,
        "thresholds": {
            "lateness_p99_max_ns": _LATENESS_LIMIT_NS,
            "10ms_max_formula": "ceil(2 * rate * 0.010) + 1",
            "100ms_max_formula": "ceil(1.25 * rate * 0.100) + 1",
        },
        "population": "measured-phase source initiation timestamps, before encoding/enqueue; not broker receipt",
        "bucket_method": "fixed half-open buckets anchored at measurement start; trailing partial reported separately, excluded from max gate",
    }
