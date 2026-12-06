"""Strict canonical-data validation and chronological splits from spec 002.

The source adapter must establish provenance and request-time feature eligibility.
This bounded-slice loader retains all rows and event IDs in memory.
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from math import isfinite
from pathlib import Path

_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z")
_SPLITS = ("fit", "tune", "calibrate", "test")
_BOUNDARIES = ("fit_start", "tune_start", "calibrate_start", "test_start", "test_end")
_FIELDS = {"event_id", "event_time", "label", "features"}
_FORBIDDEN_FEATURES = {"label", "click", "target", "payprice", "bidprice", "logtype", "conversion"}


def parse_timestamp(value: str) -> datetime:
    """Parse an explicit UTC timestamp, refusing ambiguity or precision loss."""
    if not isinstance(value, str) or _TIMESTAMP.fullmatch(value) is None:
        raise ValueError("timestamp must be YYYY-MM-DDTHH:MM:SS[.1-6 digits]Z")
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"invalid UTC calendar timestamp: {value!r}") from error


def _format_timestamp(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class Record:
    """A validated source record; labels are deliberately outside features."""

    event_id: str
    event_time: datetime
    label: int
    features: dict[str, str | float | None]

    def __post_init__(self) -> None:
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise ValueError("event_id must be a nonblank string")
        if not isinstance(self.event_time, datetime) or self.event_time.utcoffset() != timedelta(0):
            raise ValueError("event_time must be a UTC-aware datetime")
        if type(self.label) is not int or self.label not in (0, 1):
            raise ValueError("label must be integer 0 or 1, not boolean")
        object.__setattr__(self, "features", validate_features(self.features))


@dataclass(frozen=True, slots=True)
class SplitPlan:
    """Four chronological, nonoverlapping half-open periods."""

    fit_start: str
    tune_start: str
    calibrate_start: str
    test_start: str
    test_end: str
    _times: tuple[datetime, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        times = tuple(parse_timestamp(value) for value in self.boundaries.values())
        if any(left >= right for left, right in zip(times[:-1], times[1:], strict=True)):
            raise ValueError("split boundaries must be strictly increasing")
        object.__setattr__(self, "_times", times)

    @property
    def boundaries(self) -> dict[str, str]:
        return {name: getattr(self, name) for name in _BOUNDARIES}

    def split_for(self, event_time: datetime) -> str:
        for name, start, end in zip(_SPLITS, self._times[:-1], self._times[1:], strict=True):
            if start <= event_time < end:
                return name
        raise ValueError("event_time is outside the declared split periods")


@dataclass(frozen=True, slots=True)
class Dataset:
    """An audited bounded slice and its JSON-compatible provenance summary."""

    splits: dict[str, list[Record]]
    manifest: dict


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"nonstandard JSON number: {value}")


def validate_feature_names(names: Iterable[str]) -> None:
    """Share direct outcome-field and blank-name rejection with serving code."""
    found = False
    for name in names:
        found = True
        if not isinstance(name, str) or not name.strip():
            raise ValueError("feature names must be nonblank strings")
        if name.strip().casefold() in _FORBIDDEN_FEATURES:
            raise ValueError(f"forbidden outcome feature: {name!r}")
    if not found:
        raise ValueError("features must have at least one name")


def validate_features(raw: object) -> dict[str, str | float | None]:
    if not isinstance(raw, dict) or not raw:
        raise ValueError("features must be a nonempty object")
    validate_feature_names(raw)
    result: dict[str, str | float | None] = {}
    for name, value in raw.items():
        if value is None or isinstance(value, str):
            result[name] = value
        elif not isinstance(value, bool) and isinstance(value, (int, float)):
            try:
                number = float(value)
            except OverflowError as error:
                raise ValueError(
                    f"feature {name!r} cannot be represented as a finite float"
                ) from error
            if not isfinite(number):
                raise ValueError(f"feature {name!r} must be finite")
            result[name] = number
        else:
            raise ValueError(f"unsupported feature value for {name!r}")
    return result


def parse_record(raw_line: bytes) -> Record:
    text = raw_line.decode("utf-8")
    if not text.strip():
        raise ValueError("blank JSONL line")
    raw = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    if not isinstance(raw, dict) or set(raw) != _FIELDS:
        raise ValueError("record must contain exactly event_id, event_time, label, features")
    return Record(
        raw["event_id"], parse_timestamp(raw["event_time"]), raw["label"], raw["features"]
    )


def _check_record_order(record: Record, previous: datetime | None, seen_ids: set[str]) -> datetime:
    if not isinstance(record, Record):
        raise ValueError("splits must contain Record instances")
    if record.event_id in seen_ids:
        raise ValueError(f"duplicate event_id: {record.event_id!r}")
    if previous is not None and record.event_time < previous:
        raise ValueError("records must be chronological (nondecreasing event_time)")
    seen_ids.add(record.event_id)
    return record.event_time


def validate_splits(splits: dict[str, list[Record]]) -> None:
    """Reject overlapping/duplicate training data even when loading was bypassed.

    Class support is a model-training requirement, not a data-audit requirement.
    """
    _validate_roles(splits, _SPLITS)


def validate_development_splits(splits: dict[str, list[Record]]) -> None:
    """Use the same chronology/identity guards without admitting a test period."""
    _validate_roles(splits, _SPLITS[:3])


def _validate_roles(splits: dict[str, list[Record]], roles: tuple[str, ...]) -> None:
    if not isinstance(splits, dict) or set(splits) != set(roles):
        raise ValueError(f"exactly {'/'.join(roles)} splits are required")
    seen_ids: set[str] = set()
    previous_split_end: datetime | None = None
    for name in roles:
        records = splits[name]
        if not isinstance(records, list) or not records:
            raise ValueError(f"split {name!r} must be a nonempty list")
        previous_time: datetime | None = None
        for record in records:
            previous_time = _check_record_order(record, previous_time, seen_ids)
        if previous_split_end is not None and records[0].event_time <= previous_split_end:
            raise ValueError(f"split {name!r} overlaps previous chronological period")
        previous_split_end = previous_time


def load_dataset(path: Path, plan: SplitPlan) -> Dataset:
    """Validate original bytes once; never return a silently filtered dataset."""
    splits: dict[str, list[Record]] = {name: [] for name in _SPLITS}
    digest = sha256()
    byte_count = 0
    seen_ids: set[str] = set()
    previous_time: datetime | None = None

    with path.open("rb") as source:
        for line_number, raw_line in enumerate(source, 1):
            digest.update(raw_line)
            byte_count += len(raw_line)
            try:
                record = parse_record(raw_line)
                previous_time = _check_record_order(record, previous_time, seen_ids)
                split = plan.split_for(record.event_time)
            except (ValueError, UnicodeDecodeError) as error:
                raise ValueError(f"line {line_number}: {error}") from error
            splits[split].append(record)

    if not seen_ids:
        raise ValueError("dataset is empty")
    validate_splits(splits)

    manifest = {
        "input_sha256": digest.hexdigest(),
        "byte_count": byte_count,
        "record_count": len(seen_ids),
        "split_boundaries": plan.boundaries,
        "splits": {
            name: {
                "count": len(records),
                "positive_count": sum(record.label for record in records),
                "min_event_time": _format_timestamp(records[0].event_time),
                "max_event_time": _format_timestamp(records[-1].event_time),
            }
            for name, records in splits.items()
        },
    }
    return Dataset(splits, manifest)
