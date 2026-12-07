"""Optional bounded worker diagnostics; all application spans use perf_counter_ns."""

import json
import math
import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from ctr_platform.artifacts import canonical_json


def _ns(value: int, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer nanosecond value")
    return value


@dataclass(frozen=True, slots=True)
class PredictionTiming:
    """One predict call; model_call includes the wrapper, not exclusively native C."""

    row_count: int
    transform_start_ns: int
    transform_end_ns: int
    model_call_start_ns: int
    model_call_end_ns: int
    postprocess_end_ns: int

    def __post_init__(self) -> None:
        if type(self.row_count) is not int or self.row_count <= 0:
            raise ValueError("row_count must be a positive integer")
        stamps = [
            getattr(self, name)
            for name in (
                "transform_start_ns",
                "transform_end_ns",
                "model_call_start_ns",
                "model_call_end_ns",
                "postprocess_end_ns",
            )
        ]
        for stamp in stamps:
            _ns(stamp, "prediction timestamp")
        if any(left > right for left, right in zip(stamps[:-1], stamps[1:], strict=True)):
            raise ValueError("prediction timing boundaries must not run backwards")


class BatchDiagnostics:
    """One bounded consumed batch; the caller owns the existing processing order."""

    def __init__(
        self,
        writer,
        sequence: int,
        consumed_count: int,
        consume_start_ns: int,
        consume_return_ns: int,
    ):
        if type(consumed_count) is not int or not 1 <= consumed_count <= 1024:
            raise ValueError("consumed_count must be within [1,1024]")
        _ns(consume_start_ns, "consume start")
        _ns(consume_return_ns, "consume return")
        if consume_return_ns < consume_start_ns:
            raise ValueError("consume return precedes start")
        self.writer = writer
        self.record = {
            "kind": "worker_batch",
            "batch_sequence": sequence,
            "batch_id": f"{writer.pid}:{sequence}",
            "consumed_count": consumed_count,
            "consume_start_ns": consume_start_ns,
            "consume_return_ns": consume_return_ns,
            "consume_duration_ns": consume_return_ns - consume_start_ns,
            "stages": {},
            "prediction": {
                "call_count": 0,
                "row_count": 0,
                "transform_total_ns": 0,
                "model_call_total_ns": 0,
                "postprocess_total_ns": 0,
            },
            "delivery_callbacks": {
                "count": 0,
                "error_count": 0,
                "first_observed_ns": None,
                "last_observed_ns": None,
            },
            "stage_scope": "local monotonic aggregates; repeated spans can be discontiguous; callback observations overlap client calls",
        }

    def add_span(self, name: str, started_ns: int, ended_ns: int) -> None:
        _ns(started_ns, "span start")
        _ns(ended_ns, "span end")
        if not isinstance(name, str) or not name or ended_ns < started_ns:
            raise ValueError("span name and forward boundaries are required")
        span = self.record["stages"].setdefault(
            name,
            {
                "count": 0,
                "total_ns": 0,
                "first_start_ns": started_ns,
                "last_end_ns": ended_ns,
            },
        )
        span["count"] += 1
        span["total_ns"] += ended_ns - started_ns
        span["first_start_ns"] = min(span["first_start_ns"], started_ns)
        span["last_end_ns"] = max(span["last_end_ns"], ended_ns)

    def record_prediction(self, timing: PredictionTiming) -> None:
        if not isinstance(timing, PredictionTiming):
            raise TypeError("prediction callback must provide PredictionTiming")
        values = self.record["prediction"]
        if values["row_count"] + timing.row_count > self.record["consumed_count"]:
            raise ValueError("predicted rows exceed this consumed batch")
        values["call_count"] += 1
        values["row_count"] += timing.row_count
        values["transform_total_ns"] += timing.transform_end_ns - timing.transform_start_ns
        values["model_call_total_ns"] += timing.model_call_end_ns - timing.model_call_start_ns
        values["postprocess_total_ns"] += timing.postprocess_end_ns - timing.model_call_end_ns

    def observe_delivery(self, error: object, *, observed_ns: int | None = None) -> None:
        stamp = (
            time.perf_counter_ns()
            if observed_ns is None
            else _ns(observed_ns, "callback observation")
        )
        values = self.record["delivery_callbacks"]
        values["count"] += 1
        values["error_count"] += int(error is not None)
        first, last = values["first_observed_ns"], values["last_observed_ns"]
        values["first_observed_ns"] = stamp if first is None else min(stamp, first)
        values["last_observed_ns"] = stamp if last is None else max(stamp, last)

    def set_outcomes(self, outcomes: dict) -> None:
        self.record["outcomes"] = dict(outcomes)

    def set_source_positions(self, positions: Sequence[tuple[str, int, int]]) -> None:
        ranges = {}
        for topic, partition, offset in positions:
            key = topic, partition
            item = ranges.setdefault(
                key,
                {
                    "topic": topic,
                    "partition": partition,
                    "first_offset": offset,
                    "last_offset": offset,
                    "record_count": 0,
                },
            )
            item["last_offset"] = offset
            item["record_count"] += 1
        self.record["source_ranges"] = [ranges[key] for key in sorted(ranges)]
        self.record["source_range_scope"] = (
            "observed first/last coordinates and counts; offsets need not be contiguous"
        )

    def __enter__(self):
        return self

    def __exit__(self, exception_type, _exception, _traceback) -> None:
        self.record["status"] = (
            "failed"
            if exception_type
            else ("committed" if "commit" in self.record["stages"] else "completed")
        )
        if exception_type is not None:
            self.record["error_type"] = exception_type.__name__
        self.writer.write(self.record)
        self.writer.flush()


def _nonfinite(_value: str) -> None:
    raise ValueError("native statistics contain a nonfinite JSON constant")


def _scalar(value: object):
    if isinstance(value, str):
        return value[:256]
    if type(value) in (int, float) and math.isfinite(value):
        return value
    if type(value) is bool:
        return value
    return None


class WorkerDiagnostics:
    """Exclusive buffered JSONL; no retained histories or hidden I/O failures."""

    def __init__(
        self,
        path: Path,
        *,
        pid: int | None = None,
        bundle_id: str | None = None,
        max_record_bytes: int = 1_048_576,
    ):
        self.pid = os.getpid() if pid is None else pid
        if type(self.pid) is not int or self.pid <= 0:
            raise ValueError("pid must be a positive integer")
        if type(max_record_bytes) is not int or not 256 <= max_record_bytes <= 1_048_576:
            raise ValueError("record byte bound must be within [256,1048576]")
        self.bundle_id = bundle_id
        self.max_record_bytes = max_record_bytes
        self.sequence = 0
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._stream = target.open("xb", buffering=65_536)

    def batch(
        self, consumed_count: int, consume_start_ns: int, consume_return_ns: int
    ) -> BatchDiagnostics:
        self.sequence += 1
        return BatchDiagnostics(
            self, self.sequence, consumed_count, consume_start_ns, consume_return_ns
        )

    def write(self, record: dict) -> None:
        payload = (
            canonical_json(
                {"diagnostics_version": 1, "pid": self.pid, "bundle_id": self.bundle_id, **record}
            )
            + b"\n"
        )
        if len(payload) > self.max_record_bytes:
            raise ValueError("diagnostic record exceeds its explicit byte bound")
        self._stream.write(payload)

    def flush(self) -> None:
        self._stream.flush()

    def stats_callback(self, role: str) -> Callable[[str], None]:
        if role not in ("producer", "consumer"):
            raise ValueError("native client role must be producer or consumer")
        return lambda payload: self._native_stats(role, payload)

    def _native_stats(self, role: str, payload: str) -> None:
        observed = time.perf_counter_ns()
        if (
            not isinstance(payload, str)
            or len(payload) > 1_048_576
            or len(payload.encode("utf-8")) > 1_048_576
        ):
            raise ValueError("native statistics exceed the input byte bound")
        raw = json.loads(payload, parse_constant=_nonfinite)
        if not isinstance(raw, dict):
            raise ValueError("native statistics must be an object")
        if (
            not isinstance(raw.get("name"), str)
            or not raw["name"].strip()
            or raw.get("type") != role
            or type(raw.get("ts")) is not int
            or raw["ts"] < 0
        ):
            raise ValueError("native statistics require a client name, matching type and timestamp")
        record = {
            "kind": "native_stats",
            "client_role": role,
            "callback_observed_ns": observed,
            "native_snapshot_monotonic_us": _scalar(raw.get("ts")),
            "timing_scope": "native snapshots are asynchronous; callback delivery can lag snapshot time; clock domains are not interchangeable",
            "native_latency_units": "microseconds except throttle milliseconds",
            "client": {
                name: _scalar(raw[name])
                for name in (
                    "name",
                    "type",
                    "client_id",
                    "age",
                    "replyq",
                    "msg_cnt",
                    "msg_size",
                    "txmsgs",
                    "rxmsgs",
                )
                if name in raw
            },
            "brokers": {},
        }
        brokers = raw.get("brokers", {})
        if not isinstance(brokers, dict):
            raise ValueError("native brokers must be an object")
        selected = list(brokers.items())[:32]
        record["brokers_omitted"] = max(0, len(brokers) - len(selected))
        for name, values in selected:
            if not isinstance(values, dict):
                raise ValueError("native broker statistics must be objects")
            broker = {
                key: _scalar(values[key])
                for key in (
                    "state",
                    "outbuf_cnt",
                    "outbuf_msg_cnt",
                    "waitresp_cnt",
                    "waitresp_msg_cnt",
                    "req_timeouts",
                    "txerrs",
                    "txretries",
                    "rxerrs",
                    "connects",
                    "disconnects",
                )
                if key in values
            }
            for window in ("int_latency", "outbuf_latency", "rtt", "throttle"):
                if isinstance(values.get(window), dict):
                    broker[window] = {
                        key: _scalar(values[window][key])
                        for key in (
                            "min",
                            "max",
                            "avg",
                            "cnt",
                            "p50",
                            "p95",
                            "p99",
                        )
                        if key in values[window]
                    }
            record["brokers"][name[:256]] = broker
        partitions = []
        topics = raw.get("topics", {})
        if not isinstance(topics, dict):
            raise ValueError("native topics must be an object")
        total_partitions = 0
        for topic in topics.values():
            if not isinstance(topic, dict):
                raise ValueError("native topic statistics must be objects")
            entries = topic.get("partitions", {})
            if not isinstance(entries, dict):
                raise ValueError("native partitions must be an object")
            total_partitions += len(entries)
            for item in entries.values():
                if len(partitions) < 256:
                    partitions.append(item)
        totals = {
            "selected_partitions": len(partitions),
            "partitions_omitted": total_partitions - len(partitions),
            "fetchq_cnt": 0,
            "fetchq_size": 0,
            "scope": "selected native queue gauges; not independent committed-offset lag",
        }
        for item in partitions:
            if not isinstance(item, dict):
                raise ValueError("native partition statistics must be objects")
            for key in ("fetchq_cnt", "fetchq_size"):
                value = item.get(key)
                if type(value) in (int, float) and math.isfinite(value) and value >= 0:
                    totals[key] += value
        record["partition_totals"] = totals
        self.write(record)

    def close(self) -> None:
        self._stream.close()

    def __enter__(self):
        return self

    def __exit__(self, _exception_type, _exception, _traceback) -> None:
        self.close()
