"""Strict, bounded Kafka job/result envelopes from spec 008; no broker dependency."""

import base64
import hashlib
import json
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from ctr_platform.accounting import Deadline, Observation, ScoreIdentity
from ctr_platform.artifacts import canonical_json
from ctr_platform.data import validate_features
from ctr_platform.features import FeatureRow

MAX_WIRE_BYTES = 1_048_576
DLQ_PREFIX_BYTES = 4096
_MAX_INT = 2**63 - 1
_METADATA = {"schema_version", "run_id", "event_id", "bundle_id", "emitted_at_ns", "ttl_ns"}
_SOURCE_FIELDS = {"topic", "partition", "offset"}
_TIMING_FIELDS = {"received_at_ns", "completed_at_ns", "scoring_ns", "batch_size"}
_FEATURES_PLACEHOLDER = b'"features":null'


def _integer(value: object, name: str, *, minimum: int = 0) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not minimum <= value <= _MAX_INT:
        raise ValueError(f"{name} is outside the wire integer range")
    return value


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 4096:
        raise ValueError(f"{name} must be a nonblank string of at most 4096 characters")
    return value


def _reason(value: object) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[a-z][a-z0-9_]{0,79}", value) is None:
        raise ValueError("reason must be a short lowercase code, not an exception trace")
    return value


def _fields(value: object, expected: set[str]) -> dict:
    if not isinstance(value, dict) or set(value) != expected:
        raise ValueError("wire object has unknown or missing fields")
    return value


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _nonfinite(value: str) -> None:
    raise ValueError("non-finite JSON constant")


def _load(payload: bytes) -> dict:
    if not isinstance(payload, bytes):
        raise TypeError("wire payload must be bytes")
    if len(payload) > MAX_WIRE_BYTES:
        raise ValueError("wire payload exceeds 1 MiB")
    try:
        raw = json.loads(
            payload.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_nonfinite
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("invalid wire JSON") from error
    if not isinstance(raw, dict):
        raise ValueError("wire envelope must be an object")
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != 1:
        raise ValueError("unsupported wire schema version")
    return raw


def _context(identity: ScoreIdentity, deadline: Deadline) -> dict:
    if not isinstance(identity, ScoreIdentity) or not isinstance(deadline, Deadline):
        raise TypeError("identity and deadline must be domain records")
    for name, value in (
        ("run_id", identity.run_id),
        ("event_id", identity.event_id),
        ("bundle_id", identity.bundle_version),
    ):
        _text(value, name)
    _integer(deadline.emitted_at_ns, "emitted_at_ns")
    _integer(deadline.ttl_ns, "ttl_ns", minimum=1)
    _integer(deadline.expires_at_ns, "expires_at_ns")
    return {
        "schema_version": 1,
        "run_id": identity.run_id,
        "event_id": identity.event_id,
        "bundle_id": identity.bundle_version,
        "emitted_at_ns": deadline.emitted_at_ns,
        "ttl_ns": deadline.ttl_ns,
    }


def _decode_context(raw: dict) -> tuple[ScoreIdentity, Deadline]:
    return (
        ScoreIdentity(raw["run_id"], raw["event_id"], raw["bundle_id"]),
        Deadline(raw["emitted_at_ns"], raw["ttl_ns"]),
    )


def _bounded_wire(payload: bytes) -> bytes:
    if len(payload) > MAX_WIRE_BYTES:
        raise ValueError("wire payload exceeds 1 MiB")
    return payload


def _encode(raw: dict) -> bytes:
    return _bounded_wire(canonical_json(raw))


@dataclass(frozen=True, slots=True, init=False)
class PreparedJobFeatures:
    """Owned canonical feature bytes for a previously audited replay corpus.

    This does not accept raw JSON or cache request identity/deadline metadata.
    Ordinary jobs and consumers retain their existing strict validation paths.
    """

    _canonical_features: bytes = field(repr=False)

    def __init__(self, features: FeatureRow):
        normalized = validate_features(dict(features))
        object.__setattr__(self, "_canonical_features", canonical_json(normalized))

    @property
    def size_bytes(self) -> int:
        """Cached payload bytes only, not Python-object overhead or process RSS."""
        return len(self._canonical_features)

    def encode(self, identity: ScoreIdentity, deadline: Deadline) -> bytes:
        if not isinstance(self, PreparedJobFeatures):
            raise TypeError("prepared features must be a PreparedJobFeatures record")
        header = canonical_json({**_context(identity, deadline), "features": None})
        # The header contains no feature text; all dynamic strings are escaped
        # by the shared encoder. Only this locally generated structural field
        # can match, even when identity/feature text contains the same spelling.
        if header.count(_FEATURES_PLACEHOLDER) != 1:
            raise RuntimeError("prepared job header feature-placeholder invariant failed")
        payload = header.replace(
            _FEATURES_PLACEHOLDER, b'"features":' + self._canonical_features, 1
        )
        return _bounded_wire(payload)


@dataclass(frozen=True)
class ScoreJob:
    identity: ScoreIdentity
    deadline: Deadline
    features: FeatureRow

    def __post_init__(self) -> None:
        _context(self.identity, self.deadline)
        validated = validate_features(dict(self.features))
        object.__setattr__(self, "features", MappingProxyType(validated))

    def to_bytes(self) -> bytes:
        return encode_job(self)

    @classmethod
    def from_bytes(cls, payload: bytes, *, expected_bundle_id: str) -> "ScoreJob":
        return decode_job(payload, expected_bundle_id=expected_bundle_id)


def encode_job(job: ScoreJob) -> bytes:
    return _encode({**_context(job.identity, job.deadline), "features": dict(job.features)})


def decode_job(payload: bytes, *, expected_bundle_id: str) -> ScoreJob:
    _text(expected_bundle_id, "expected_bundle_id")
    raw = _fields(_load(payload), _METADATA | {"features"})
    identity, deadline = _decode_context(raw)
    if identity.bundle_version != expected_bundle_id:
        raise ValueError("job bundle differs from the worker's pinned bundle")
    if not isinstance(raw["features"], dict):
        raise ValueError("features must be a JSON object")
    return ScoreJob(identity, deadline, raw["features"])


@dataclass(frozen=True)
class SourcePosition:
    topic: str
    partition: int
    offset: int

    def __post_init__(self) -> None:
        _text(self.topic, "topic")
        _integer(self.partition, "partition")
        _integer(self.offset, "offset")

    def to_dict(self) -> dict:
        return {"topic": self.topic, "partition": self.partition, "offset": self.offset}


@dataclass(frozen=True)
class ScoreResult:
    identity: ScoreIdentity
    deadline: Deadline
    status: Literal["scored", "expired", "invalid"]
    source: SourcePosition
    received_at_ns: int
    completed_at_ns: int
    probability: float | None = None
    reason: str | None = None
    scoring_ns: int = 0
    batch_size: int = 1

    def __post_init__(self) -> None:
        _context(self.identity, self.deadline)
        if not isinstance(self.source, SourcePosition):
            raise TypeError("source must be SourcePosition")
        for name in ("received_at_ns", "completed_at_ns", "scoring_ns"):
            _integer(getattr(self, name), name)
        _integer(self.batch_size, "batch_size", minimum=1)
        if not self.deadline.emitted_at_ns <= self.received_at_ns <= self.completed_at_ns:
            raise ValueError("completion/receipt precedes original emission or receipt")
        if self.status == "scored":
            if type(self.probability) not in (int, float) or not 0 <= self.probability <= 1:
                raise ValueError("scored probability must be finite and within [0,1]")
            if self.reason is not None:
                raise ValueError("scored result cannot contain a terminal reason")
        elif self.status in ("expired", "invalid"):
            if self.probability is not None:
                raise ValueError("terminal result cannot contain a probability")
            _reason(self.reason)
            if self.status == "expired" and self.completed_at_ns < self.deadline.expires_at_ns:
                raise ValueError("expiry cannot precede the original deadline")
        else:
            raise ValueError("unknown result status")

    def to_bytes(self) -> bytes:
        return encode_result(self)

    def to_observation(self, observed_at_ns: int) -> Observation:
        _integer(observed_at_ns, "observed_at_ns")
        if observed_at_ns < self.completed_at_ns:
            raise ValueError("collector observation precedes worker completion; check clocks")
        if self.status == "invalid":
            raise ValueError("invalid terminal result is not a score/expiry observation")
        return Observation(
            self.identity, self.deadline, observed_at_ns, self.status, self.probability
        )


def encode_result(result: ScoreResult) -> bytes:
    return _encode(
        {
            **_context(result.identity, result.deadline),
            "status": result.status,
            "probability": result.probability,
            "reason": result.reason,
            "source": result.source.to_dict(),
            "timings": {name: getattr(result, name) for name in _TIMING_FIELDS},
        }
    )


def decode_result(payload: bytes) -> ScoreResult:
    raw = _fields(
        _load(payload), _METADATA | {"status", "probability", "reason", "source", "timings"}
    )
    identity, deadline = _decode_context(raw)
    source = SourcePosition(**_fields(raw["source"], _SOURCE_FIELDS))
    timings = _fields(raw["timings"], _TIMING_FIELDS)
    return ScoreResult(
        identity,
        deadline,
        raw["status"],
        source,
        **timings,
        probability=raw["probability"],
        reason=raw["reason"],
    )


def make_dlq(payload: bytes | None, source: SourcePosition, reason: str) -> bytes:
    if payload is not None and not isinstance(payload, bytes):
        raise TypeError("poison payload must be bytes or a tombstone")
    if not isinstance(source, SourcePosition):
        raise TypeError("source must be SourcePosition")
    _reason(reason)
    value = payload or b""
    return canonical_json(
        {
            "schema_version": 1,
            "source": source.to_dict(),
            "reason": reason,
            "payload_bytes": len(payload) if payload is not None else None,
            "payload_sha256": hashlib.sha256(value).hexdigest(),
            "payload_prefix_b64": base64.b64encode(value[:DLQ_PREFIX_BYTES]).decode("ascii"),
            "truncated": len(value) > DLQ_PREFIX_BYTES,
        }
    )
