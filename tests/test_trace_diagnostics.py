"""Exact coarse-stage attribution; fixture timings are not performance evidence."""

import base64
import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from ctr_platform.accounting import Deadline, ScoreIdentity
from ctr_platform.trace_diagnostics import diagnose_trace
from ctr_platform.wire import ScoreResult, SourcePosition

EPOCH = 1_800_000_000_000_000_001


def source(event="a", *, phase="measure", sent=1000):
    return {
        "kind": "source",
        "event_id": event,
        "phase": phase,
        "scheduled_monotonic_ns": 1000,
        "sent_monotonic_ns": sent,
        "emitted_at_ns": EPOCH,
    }


def result(event="a", *, status="scored", observed=1100, received=20, completed=80, run_id="run"):
    score = ScoreResult(
        ScoreIdentity(run_id, event, "bundle"),
        Deadline(EPOCH, 100),
        status,
        SourcePosition("requests", 0, 0),
        EPOCH + received,
        EPOCH + completed,
        probability=0.2 if status == "scored" else None,
        reason=None if status == "scored" else "deadline_expired",
    )
    return {
        "kind": "result",
        "observed_monotonic_ns": observed,
        "observed_epoch_ns": EPOCH + observed - 1000,
        "payload_b64": base64.b64encode(score.to_bytes()).decode(),
    }


def run(rows, *, max_events=2_000_000):
    with TemporaryDirectory() as temp:
        trace, summary = Path(temp) / "trace.jsonl", Path(temp) / "summary.json"
        trace.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        summary.write_text(
            json.dumps({"run_id": "run", "bundle_id": "bundle", "config": {"ttl_ms": 0.0001}}),
            encoding="utf-8",
        )
        return diagnose_trace(trace, summary, max_events=max_events)


def test_out_of_order_exact_boundary_and_warmup_exclusion():
    report = run([result(), source(), source("warm", phase="warmup"), result("warm")])
    cohort = report["cohorts"]["timely_scored"]
    assert cohort["count"] == 1
    assert cohort["spans_ms"]["input_age"]["p50"] == 20 / 1e6
    assert cohort["spans_ms"]["worker_residence"]["p50"] == 60 / 1e6
    assert cohort["spans_ms"]["output_observation"]["p50"] == 20 / 1e6
    assert report["epoch_monotonic_deadline_disagreements"] == 0


def test_late_and_expired_cohorts_unresolved_unsent_not_imputed():
    report = run(
        [
            source(),
            result(observed=1101),
            source("expired"),
            result("expired", status="expired", received=100, completed=101, observed=1120),
            source("missing"),
            source("unsent", sent=None),
        ]
    )
    assert report["late_scores_built_by_epoch_deadline"] == 1
    assert report["expired_at_worker_receipt"] == 1
    assert report["measured"] == {"scheduled": 4, "sent": 3, "unsent": 1, "unresolved": 1}
    assert report["cohorts"]["late_scored"]["count"] == 1


@pytest.mark.parametrize(
    "rows,match",
    [
        ([source(), source()], "duplicate source"),
        ([source(), result(), result()], "duplicate result"),
        ([source(), result("unknown")], "unknown source"),
        ([source(sent=None), result()], "unsent"),
        ([source(), result(observed=1070)], "negative"),
    ],
)
def test_ambiguous_or_corrupt_traces_fail_closed(rows, match):
    with pytest.raises(ValueError, match=match):
        run(rows)


def test_explicit_identity_bound():
    with pytest.raises(ValueError, match="bound"):
        run([source(), source("b")], max_events=1)


def test_original_epoch_deadline_cannot_be_replaced():
    row = source()
    row["emitted_at_ns"] += 1
    with pytest.raises(ValueError, match="original deadline"):
        run([row, result()])


def test_epoch_boundary_disagreement_remains_visible():
    row = result()
    row["observed_epoch_ns"] += 1
    report = run([source(), row])
    assert report["cohorts"]["timely_scored"]["count"] == 1
    assert report["epoch_monotonic_deadline_disagreements"] == 1


def test_foreign_result_is_reported_without_borrowing_its_completion():
    report = run([source(), result(run_id="other")])
    assert report["foreign_results"] == 1
    assert report["measured"]["unresolved"] == 1
    assert report["cohorts"]["timely_scored"]["count"] == 0


@pytest.mark.parametrize(
    "row",
    [
        {**source(), "event_id": " "},
        {**source(), "phase": "drain"},
        {**source(), "sent_monotonic_ns": True},
        {**source(), "sent_monotonic_ns": 999},
        {"kind": "unsupported"},
        [],
    ],
)
def test_invalid_sources_and_trace_kinds_fail_before_attribution(row):
    with pytest.raises(ValueError):
        run([row])


def test_diagnostic_cli_writes_once_and_preserves_existing_report():
    from ctr_platform.cli import main

    with TemporaryDirectory() as temp:
        root = Path(temp)
        trace, summary, output = root / "trace.jsonl", root / "summary.json", root / "report.json"
        trace.write_text("\n".join(json.dumps(row) for row in [source(), result()]) + "\n")
        summary.write_text(
            json.dumps({"run_id": "run", "bundle_id": "bundle", "config": {"ttl_ms": 0.0001}})
        )
        args = [
            "diagnose",
            "--trace",
            str(trace),
            "--summary",
            str(summary),
            "--output",
            str(output),
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(args) == 0
        original = output.read_bytes()
        with contextlib.redirect_stderr(io.StringIO()):
            assert main(args) == 2
        assert output.read_bytes() == original
