"""Durable per-delivery collector audit with domain reconciliation (spec 011)."""

import sqlite3
from dataclasses import asdict
from pathlib import Path

from ctr_platform.accounting import ScoreIdentity, reconcile
from ctr_platform.wire import ScoreResult, SourcePosition, decode_result, encode_result


class ResultStore:
    """One-writer local SQLite sink; commit Kafka offsets only after record returns.

    A durable database commit and a Kafka collector-offset commit are not an
    atomic transaction. Replayed output coordinates retain their original time.
    """

    def __init__(self, path: Path | str):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        try:
            mode = self._connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if mode.lower() != "wal":
                raise ValueError("result store requires WAL journaling")
            self._connection.execute("PRAGMA synchronous=FULL")
            self._connection.execute(
                """CREATE TABLE IF NOT EXISTS deliveries (
                    output_topic TEXT NOT NULL,
                    output_partition INTEGER NOT NULL,
                    output_offset INTEGER NOT NULL,
                    payload BLOB NOT NULL,
                    observed_at_ns INTEGER NOT NULL,
                    run_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    bundle_version TEXT NOT NULL,
                    PRIMARY KEY (output_topic, output_partition, output_offset)
                )"""
            )
            self._connection.execute(
                """CREATE INDEX IF NOT EXISTS deliveries_identity
                ON deliveries (run_id, event_id, bundle_version)"""
            )
            self._connection.commit()
        except BaseException:
            self._connection.close()
            raise

    def __enter__(self) -> "ResultStore":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def close(self) -> None:
        self._connection.close()

    def record(
        self, result: ScoreResult, output_position: SourcePosition, observed_at_ns: int
    ) -> bool:
        if not isinstance(result, ScoreResult) or not isinstance(output_position, SourcePosition):
            raise TypeError("result and output_position must be wire domain records")
        # Domain clock validation is shared even for invalid terminal records.
        result.deadline.remaining_ns(observed_at_ns)
        if observed_at_ns > 2**63 - 1:
            raise ValueError("collector timestamp cannot be represented by SQLite")
        if observed_at_ns < result.completed_at_ns:
            raise ValueError("collector observation precedes worker completion")
        if result.status != "invalid":
            result.to_observation(observed_at_ns)
        payload = encode_result(result)
        key = (output_position.topic, output_position.partition, output_position.offset)
        identity = result.identity
        with self._connection:
            cursor = self._connection.execute(
                """INSERT INTO deliveries
                (output_topic, output_partition, output_offset, payload, observed_at_ns,
                 run_id, event_id, bundle_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(output_topic, output_partition, output_offset) DO NOTHING""",
                (
                    *key,
                    payload,
                    observed_at_ns,
                    identity.run_id,
                    identity.event_id,
                    identity.bundle_version,
                ),
            )
            if cursor.rowcount == 1:
                return True
            previous = self._connection.execute(
                """SELECT payload FROM deliveries
                WHERE output_topic=? AND output_partition=? AND output_offset=?""",
                key,
            ).fetchone()
            if previous is None or previous[0] != payload:
                raise ValueError("conflicting payload at an existing output position")
            return False

    def count(self) -> int:
        return self._connection.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0]

    def summary(self, identity: ScoreIdentity) -> dict:
        if not isinstance(identity, ScoreIdentity):
            raise TypeError("identity must be ScoreIdentity")
        rows = self._connection.execute(
            """SELECT payload, observed_at_ns FROM deliveries
            WHERE run_id=? AND event_id=? AND bundle_version=?
            ORDER BY observed_at_ns, output_topic, output_partition, output_offset""",
            (identity.run_id, identity.event_id, identity.bundle_version),
        ).fetchall()
        if not rows:
            return {
                "state": "pending",
                "first_score_at_ns": None,
                "on_time": False,
                "duplicate_scores": 0,
                "expired_attempts": 0,
                "invalid_attempts": 0,
                "deliveries": 0,
                "mixed_outcomes": False,
            }
        observations = []
        invalid_count = 0
        deadline = None
        for payload, observed_at_ns in rows:
            result = decode_result(payload)
            if result.identity != identity:
                raise ValueError("stored payload identity differs from indexed identity")
            if deadline is None:
                deadline = result.deadline
            elif result.deadline != deadline:
                raise ValueError("stored result deadline differs from the original deadline")
            if result.status == "invalid":
                invalid_count += 1
            else:
                observations.append(result.to_observation(observed_at_ns))
        reconciled = reconcile(identity, deadline, observations)
        summary = {
            **asdict(reconciled),
            "mixed_outcomes": reconciled.mixed_outcomes or bool(observations and invalid_count),
        }
        if not observations and invalid_count:
            summary["state"] = "invalid"
        return {**summary, "invalid_attempts": invalid_count, "deliveries": len(rows)}
