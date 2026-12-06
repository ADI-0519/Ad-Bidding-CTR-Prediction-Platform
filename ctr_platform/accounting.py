"""Pure deadline and result reconciliation rules from spec 001.

All times must belong to the same caller-established clock domain. These records
do not read clocks, persist audit history, or provide transport guarantees.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite
from typing import Literal


def _validate_ns(name: str, value: int, *, positive: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer number of nanoseconds")
    if value < (1 if positive else 0):
        qualifier = "positive" if positive else "nonnegative"
        raise ValueError(f"{name} must be {qualifier}")


@dataclass(frozen=True, slots=True)
class ScoreIdentity:
    """One logical score; retry attempts retain all three identity fields."""

    run_id: str
    event_id: str
    bundle_version: str

    def __post_init__(self) -> None:
        for name in ("run_id", "event_id", "bundle_version"):
            value = getattr(self, name)
            if not isinstance(value, str):
                raise TypeError(f"{name} must be a string")
            if not value.strip():
                raise ValueError(f"{name} must not be blank")


@dataclass(frozen=True, slots=True)
class Deadline:
    """An original emission budget, never a fresh budget at worker admission."""

    emitted_at_ns: int
    ttl_ns: int

    def __post_init__(self) -> None:
        _validate_ns("emitted_at_ns", self.emitted_at_ns)
        _validate_ns("ttl_ns", self.ttl_ns, positive=True)

    @property
    def expires_at_ns(self) -> int:
        return self.emitted_at_ns + self.ttl_ns

    def remaining_ns(self, at_ns: int) -> int:
        _validate_ns("at_ns", at_ns)
        if at_ns < self.emitted_at_ns:
            raise ValueError("at_ns precedes emission; check the clock domain")
        return max(0, self.expires_at_ns - at_ns)


@dataclass(frozen=True, slots=True)
class Observation:
    """A score or expiry observed at the collector/client, not at the worker."""

    identity: ScoreIdentity
    deadline: Deadline
    observed_at_ns: int
    outcome: Literal["scored", "expired"]
    probability: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.identity, ScoreIdentity):
            raise TypeError("identity must be a ScoreIdentity")
        if not isinstance(self.deadline, Deadline):
            raise TypeError("deadline must be a Deadline")
        _validate_ns("observed_at_ns", self.observed_at_ns)
        if self.observed_at_ns < self.deadline.emitted_at_ns:
            raise ValueError("observed_at_ns precedes emission")

        if self.outcome == "scored":
            probability = self.probability
            if isinstance(probability, bool) or not isinstance(probability, (int, float)):
                raise TypeError("a scored probability must be an int or float, not a boolean")
            if not 0 <= probability <= 1 or not isfinite(probability):
                raise ValueError("a scored probability must be finite and within [0, 1]")
        elif self.outcome == "expired":
            if self.probability is not None:
                raise ValueError("an expired observation cannot contain a probability")
            if self.observed_at_ns < self.deadline.expires_at_ns:
                raise ValueError("an expired observation cannot precede its deadline")
        else:
            raise ValueError(f"unsupported outcome: {self.outcome!r}")


@dataclass(frozen=True, slots=True)
class Reconciliation:
    """One logical outcome, with retry effects exposed rather than overwritten."""

    state: Literal["pending", "scored", "expired"]
    first_score_at_ns: int | None
    on_time: bool
    duplicate_scores: int
    expired_attempts: int

    @property
    def mixed_outcomes(self) -> bool:
        return self.state == "scored" and self.expired_attempts > 0


def reconcile(
    identity: ScoreIdentity,
    deadline: Deadline,
    observations: Iterable[Observation],
) -> Reconciliation:
    """Summarize attempts for exactly one requested score and original deadline.

    Conflicting probabilities or mismatched request metadata invalidate an audit;
    callers must retain the input records rather than accepting last-write-wins.
    """
    if not isinstance(identity, ScoreIdentity):
        raise TypeError("identity must be a ScoreIdentity")
    if not isinstance(deadline, Deadline):
        raise TypeError("deadline must be a Deadline")

    score_count = 0
    expired_count = 0
    first_score_at_ns: int | None = None
    first_probability: float | None = None

    for observation in observations:
        if not isinstance(observation, Observation):
            raise TypeError("observations must contain Observation records")
        if observation.identity != identity:
            raise ValueError("observation identity differs from the requested score identity")
        if observation.deadline != deadline:
            raise ValueError("observation deadline differs from the original deadline")

        if observation.outcome == "expired":
            expired_count += 1
            continue

        if first_probability is not None and observation.probability != first_probability:
            raise ValueError("conflicting probabilities for one logical score")
        first_probability = observation.probability
        score_count += 1
        if first_score_at_ns is None or observation.observed_at_ns < first_score_at_ns:
            first_score_at_ns = observation.observed_at_ns

    state: Literal["pending", "scored", "expired"] = "pending"
    if score_count:
        state = "scored"
    elif expired_count:
        state = "expired"

    return Reconciliation(
        state=state,
        first_score_at_ns=first_score_at_ns,
        on_time=first_score_at_ns is not None and first_score_at_ns <= deadline.expires_at_ns,
        duplicate_scores=max(0, score_count - 1),
        expired_attempts=expired_count,
    )
