"""Retrospective coarse spans, with exact epoch integers and bounded identities."""

import base64
import hashlib
import json
import math
from array import array
from dataclasses import dataclass
from pathlib import Path

from ctr_platform.wire import decode_result


@dataclass(slots=True)
class _Source:
    phase: str
    scheduled: int
    sent: int | None
    emitted: int | None
    seen: bool = False


def _integer(value, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")
    return value


def _distribution(values: array) -> dict:
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": math.fsum(ordered) / len(ordered) / 1e6 if ordered else None,
        **{
            f"p{int(p * 100)}": ordered[math.ceil(p * len(ordered)) - 1] / 1e6 if ordered else None
            for p in (0.5, 0.95, 0.99)
        },
    }


def _rows(path: Path, digest, limit: int):
    with path.open("rb") as stream:
        for number, raw in enumerate(stream, 1):
            if number > limit:
                raise ValueError("trace line bound exceeded")
            digest.update(raw)
            row = json.loads(raw)
            if not isinstance(row, dict) or row.get("kind") not in (
                "source",
                "result",
                "input_ack",
                "gc_pause",
            ):
                raise ValueError(f"unsupported trace record at line {number}")
            yield row


def diagnose_trace(trace: Path, summary_path: Path, *, max_events: int = 2_000_000) -> dict:
    """Reject retry traces; independently audited normal traces can be attributed.

    State is O(source identities), not a memory-constant monitoring service. Two
    passes support outputs written before their source log line without storing
    result payloads. Epoch spans are not pure broker/network latency.
    """
    if type(max_events) is not int or not 1 <= max_events <= 2_000_000:
        raise ValueError("identity bound must be within [1,2000000]")
    summary_bytes = Path(summary_path).read_bytes()
    summary = json.loads(summary_bytes)
    run_id, bundle_id = summary["run_id"], summary["bundle_id"]
    ttl = _integer(int(summary["config"]["ttl_ms"] * 1e6), "TTL")
    if ttl <= 0:
        raise ValueError("TTL must be positive")
    trace = Path(trace)
    sources: dict[str, _Source] = {}
    first_digest, second_digest = hashlib.sha256(), hashlib.sha256()
    for row in _rows(trace, first_digest, 10 * max_events + 10_000):
        if row["kind"] != "source":
            continue
        event = row["event_id"]
        if not isinstance(event, str) or not event.strip():
            raise ValueError("source identity must be nonblank text")
        if event in sources:
            raise ValueError("duplicate source identity")
        if len(sources) >= max_events:
            raise ValueError("source identity bound exceeded")
        phase = row["phase"]
        if phase not in ("warmup", "measure"):
            raise ValueError("unsupported source phase")
        scheduled = _integer(row["scheduled_monotonic_ns"], "source schedule")
        sent = row["sent_monotonic_ns"]
        emitted = row.get("emitted_at_ns")
        if sent is not None:
            sent = _integer(sent, "source send")
            emitted = _integer(emitted, "source emission")
            if sent < scheduled:
                raise ValueError("negative source scheduling delay")
        sources[event] = _Source(phase, scheduled, sent, emitted)

    names = ("input_age", "worker_residence", "output_observation", "scheduling_lateness")
    spans = {
        cohort: {name: array("q") for name in names}
        for cohort in ("timely_scored", "late_scored", "expired", "invalid")
    }
    expired_at_receipt = built_by_deadline = disagreements = foreign = 0
    for row in _rows(trace, second_digest, 10 * max_events + 10_000):
        if row["kind"] != "result":
            continue
        payload = base64.b64decode(row["payload_b64"], validate=True)
        result = decode_result(payload)
        if result.identity.run_id != run_id:
            foreign += 1
            continue
        source = sources.get(result.identity.event_id)
        if source is None:
            raise ValueError("result has unknown source identity")
        if source.seen:
            raise ValueError("duplicate result: retry traces require the reconciliation oracle")
        source.seen = True
        if source.sent is None:
            raise ValueError("result for unsent source")
        if result.identity.bundle_version != bundle_id or (
            result.deadline.emitted_at_ns != source.emitted or result.deadline.ttl_ns != ttl
        ):
            raise ValueError("result bundle or original deadline differs from source")
        observed = _integer(row["observed_monotonic_ns"], "collector monotonic observation")
        epoch = _integer(row["observed_epoch_ns"], "collector epoch observation")
        values = (
            result.received_at_ns - source.emitted,
            result.completed_at_ns - result.received_at_ns,
            epoch - result.completed_at_ns,
            source.sent - source.scheduled,
        )
        if min(values) < 0 or observed < source.sent:
            raise ValueError("negative coarse span: clock or trace inconsistency")
        if source.phase != "measure":
            continue
        timely = observed - source.sent <= ttl
        if result.status == "scored":
            cohort = "timely_scored" if timely else "late_scored"
            disagreements += timely != (epoch <= result.deadline.expires_at_ns)
            if not timely and result.completed_at_ns <= result.deadline.expires_at_ns:
                built_by_deadline += 1
        else:
            cohort = result.status
            if cohort == "expired" and result.received_at_ns >= result.deadline.expires_at_ns:
                expired_at_receipt += 1
        for name, value in zip(names, values, strict=True):
            spans[cohort][name].append(value)
    if first_digest.digest() != second_digest.digest():
        raise ValueError("trace changed between diagnostic passes")
    measured = [source for source in sources.values() if source.phase == "measure"]
    return {
        "analysis_version": 1,
        "trace_sha256": first_digest.hexdigest(),
        "summary_sha256": hashlib.sha256(summary_bytes).hexdigest(),
        "run_id": run_id,
        "bundle_id": bundle_id,
        "measured": {
            "scheduled": len(measured),
            "sent": sum(source.sent is not None for source in measured),
            "unsent": sum(source.sent is None for source in measured),
            "unresolved": sum(source.sent is not None and not source.seen for source in measured),
        },
        "foreign_results": foreign,
        "expired_at_worker_receipt": expired_at_receipt,
        "late_scores_built_by_epoch_deadline": built_by_deadline,
        "epoch_monotonic_deadline_disagreements": disagreements,
        "cohorts": {
            cohort: {
                "count": len(values["input_age"]),
                "spans_ms": {name: _distribution(samples) for name, samples in values.items()},
            }
            for cohort, values in spans.items()
        },
        "scope": "Exact integer coarse epoch spans; primary classification uses same-process "
        "source/collector monotonic clocks. Input includes consume wait/scheduling; output "
        "starts before serialization. Not pure broker/network or native inference latency. "
        "Cross-clock uncertainty remains. Do not add component percentiles. "
        "Does not validate ACK accounting or override experiment validity/SLO flags.",
    }
