"""Predeclared, block-randomized study control using the one experiment harness."""

import json
import random
import re
import time
from pathlib import Path

from ctr_platform.artifacts import file_sha256, write_json
from ctr_platform.benchmark import (
    validate_limits,
    validate_source_encoding_mode,
    validate_source_poll_tail_ns,
)
from ctr_platform.experiment import _read_broker_environment, run_experiment
from ctr_platform.kafka import TopicSet, delete_topics
from ctr_platform.resource_observer import validate_resource_monitor_mode
from ctr_platform.study_design import SAFE_STUDY_ID, resolve_contrasts
from ctr_platform.trace_io import validate_audit_buffer_bytes, validate_writer_mode
from ctr_platform.worker import WorkerConfig

_COMMON = {"warmup_seconds", "measure_seconds", "drain_seconds", "ttl_ms", "max_records"}


def build_schedule(case_ids: list[str], *, repeats: int, seed: int) -> list[dict]:
    if (
        not case_ids
        or len(set(case_ids)) != len(case_ids)
        or any(
            not isinstance(value, str) or SAFE_STUDY_ID.fullmatch(value) is None
            for value in case_ids
        )
    ):
        raise ValueError("case IDs must be unique safe names")
    if type(repeats) is not int or not 1 <= repeats <= 20 or type(seed) is not int:
        raise ValueError("repeats must be within [1,20] and random seed must be an integer")
    randomizer = random.Random(seed)
    schedule = []
    for repeat in range(repeats):
        block = list(case_ids)
        randomizer.shuffle(block)
        schedule.extend(
            {
                "case_id": case,
                "repeat": repeat,
                "relative_output": f"runs/{case}/repeat-{repeat:02d}",
            }
            for case in block
        )
    return schedule


def _configuration(path: Path) -> tuple[dict, list[dict]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    allowed = {
        "data",
        "bundle_path",
        "bootstrap_servers",
        "cases",
        "common",
        "repeats",
        "random_seed",
        "baseline_case",
        "contrasts",
        "worker_cpu_ids",
        "source_cpu_ids",
        "cleanup_topics_after_run",
        "stop_on_invalid_evidence",
        "broker_environment_path",
    }
    if (
        not isinstance(raw, dict)
        or not {"data", "bundle_path", "cases", "common"} <= raw.keys()
        or set(raw) - allowed
    ):
        raise ValueError("study configuration has missing or unknown fields")
    config = {
        "bootstrap_servers": "127.0.0.1:9092",
        "repeats": 5,
        "random_seed": 42,
        "worker_cpu_ids": None,
        "source_cpu_ids": None,
        "cleanup_topics_after_run": True,
        "stop_on_invalid_evidence": False,
        "broker_environment_path": None,
        **raw,
    }
    if type(config["cleanup_topics_after_run"]) is not bool:
        raise ValueError("cleanup_topics_after_run must be a boolean")
    if type(config["stop_on_invalid_evidence"]) is not bool:
        raise ValueError("stop_on_invalid_evidence must be a boolean")
    if not isinstance(config["common"], dict) or set(config["common"]) != _COMMON:
        raise ValueError("declare every shared phase/TTL/record-budget field")
    cases = config["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= 16:
        raise ValueError("study requires 1-16 named cases")
    for case in cases:
        required = {"case_id", "workers", "batch_size", "rate"}
        if (
            not isinstance(case, dict)
            or not required <= case.keys()
            or set(case)
            - (
                required
                | {
                    "batch_wait_ms",
                    "scoring_mode",
                    "audit_writer_mode",
                    "audit_buffer_bytes",
                    "source_encoding_mode",
                    "resource_monitor_mode",
                    "source_poll_tail_ns",
                }
            )
        ):
            raise ValueError("case has missing or unknown controls")
        if type(case["workers"]) is not int or not 1 <= case["workers"] <= 12:
            raise ValueError("workers must be within [1,12]")
        WorkerConfig(
            config["bootstrap_servers"],
            "preflight",
            "preflight.requests",
            "preflight.results",
            "preflight.dlq",
            case["batch_size"],
            case.get("batch_wait_ms", 5),
            scoring_mode=case.get("scoring_mode", "vectorized"),
        )
        validate_limits(case["rate"], **config["common"])
        validate_writer_mode(case.get("audit_writer_mode", "shared"))
        validate_audit_buffer_bytes(case.get("audit_buffer_bytes", 8192))
        case["source_encoding_mode"] = validate_source_encoding_mode(
            case.get("source_encoding_mode", "per_record")
        )
        case["resource_monitor_mode"] = validate_resource_monitor_mode(
            case.get("resource_monitor_mode", "thread")
        )
        case["source_poll_tail_ns"] = validate_source_poll_tail_ns(
            case.get("source_poll_tail_ns", 0)
        )
    schedule = build_schedule(
        [case["case_id"] for case in cases], repeats=config["repeats"], seed=config["random_seed"]
    )
    resolve_contrasts(config, [case["case_id"] for case in cases])
    root = Path(__file__).resolve().parents[1]
    for name in ("data", "bundle_path"):
        value = Path(config[name])
        config[name] = str(value.resolve() if value.is_absolute() else (root / value).resolve())
    if not Path(config["data"]).is_file() or not Path(config["bundle_path"]).is_dir():
        raise ValueError("study data and model bundle must exist")
    broker = config["broker_environment_path"]
    if broker is not None:
        if not isinstance(broker, str) or not broker.strip():
            raise ValueError("broker_environment_path must be a nonblank path")
        value = Path(broker)
        broker_path = value.resolve() if value.is_absolute() else (root / value).resolve()
        _, digest = _read_broker_environment(broker_path, config["bootstrap_servers"])
        config["broker_environment_path"] = str(broker_path)
        config["broker_environment_sha256"] = digest
    return config, schedule


def run_study(config_path: Path | str, output_dir: Path | str) -> dict:
    config_path, output = Path(config_path), Path(output_dir)
    if output.exists():
        raise FileExistsError(f"study output exists: {output}")
    config, schedule = _configuration(config_path)
    output.mkdir(parents=True)
    write_json(
        output / "plan.json",
        {
            "format_version": 1,
            "config": config,
            "config_sha256": file_sha256(config_path),
            "planned_at_ns": time.time_ns(),
            "schedule": schedule,
        },
    )
    cases = {case["case_id"]: case for case in config["cases"]}
    results = []
    interrupted = False
    interruption = None
    stop = None
    try:
        for index, planned in enumerate(schedule):
            case = cases[planned["case_id"]]
            record = {**planned, "started_at_ns": time.time_ns()}
            failure_stage = "experiment"
            try:
                broker_path = config["broker_environment_path"]
                if broker_path:
                    try:
                        current_broker_hash = file_sha256(Path(broker_path))
                    except OSError as error:
                        raise ValueError("frozen broker evidence is unavailable") from error
                    if current_broker_hash != config["broker_environment_sha256"]:
                        raise ValueError("broker evidence changed from the frozen study plan")
                summary = run_experiment(
                    Path(config["data"]),
                    Path(config["bundle_path"]),
                    output / planned["relative_output"],
                    bootstrap_servers=config["bootstrap_servers"],
                    workers=case["workers"],
                    batch_size=case["batch_size"],
                    batch_wait_ms=case.get("batch_wait_ms", 5),
                    scoring_mode=case.get("scoring_mode", "vectorized"),
                    source_encoding_mode=case["source_encoding_mode"],
                    resource_monitor_mode=case["resource_monitor_mode"],
                    source_poll_tail_ns=case["source_poll_tail_ns"],
                    audit_writer_mode=case.get("audit_writer_mode", "shared"),
                    audit_buffer_bytes=case.get("audit_buffer_bytes", 8192),
                    rate=case["rate"],
                    worker_cpu_ids=config["worker_cpu_ids"],
                    source_cpu_ids=config["source_cpu_ids"],
                    broker_environment_path=Path(config["broker_environment_path"])
                    if config["broker_environment_path"]
                    else None,
                    **config["common"],
                )
                if (
                    broker_path
                    and summary.get("experiment", {}).get("broker_environment_sha256")
                    != config["broker_environment_sha256"]
                ):
                    raise ValueError("returned broker evidence differs from the frozen study plan")
                claim_valid = (
                    summary.get("claim_valid")
                    if config["stop_on_invalid_evidence"]
                    else summary["claim_valid"]
                )
                record.update({"status": "completed", "claim_valid": claim_valid})
                if config["stop_on_invalid_evidence"] and claim_valid is not True:
                    record["topic_cleanup"] = {
                        "status": "preserved",
                        "reason": "invalid_evidence_forensics",
                    }
                    metadata = summary.get("experiment")
                    if isinstance(metadata, dict) and isinstance(metadata.get("topic_prefix"), str):
                        record["topic_cleanup"]["topic_prefix"] = metadata["topic_prefix"]
                elif not config["cleanup_topics_after_run"]:
                    record["topic_cleanup"] = {"status": "disabled"}
                elif "experiment" not in summary:
                    record["topic_cleanup"] = {
                        "status": "skipped",
                        "reason": "missing_experiment_metadata",
                    }
                else:
                    failure_stage = "topic_cleanup"
                    record["topic_cleanup"] = {"status": "pending"}
                    metadata = summary["experiment"]
                    if not isinstance(metadata, dict):
                        raise ValueError("cleanup requires returned experiment metadata")
                    prefix = metadata.get("topic_prefix")
                    if (
                        not isinstance(prefix, str)
                        or re.fullmatch(r"experiment-[0-9a-f]{16}", prefix) is None
                    ):
                        raise ValueError("cleanup refuses an unverified experiment namespace")
                    topics = TopicSet.named(prefix)
                    record["topic_cleanup"].update(
                        {
                            "topic_prefix": prefix,
                            "topics": [topics.input, topics.output, topics.dlq],
                        }
                    )
                    delete_topics(config["bootstrap_servers"], topics)
                    record["topic_cleanup"]["status"] = "deleted"
            except Exception as error:
                record.update(
                    {
                        "status": "failed",
                        "claim_valid": False,
                        "error": f"{type(error).__name__}: {error}",
                        "failure_stage": failure_stage,
                    }
                )
                if failure_stage == "topic_cleanup":
                    record["topic_cleanup"].update({"status": "failed", "error": record["error"]})
            record["finished_at_ns"] = time.time_ns()
            results.append(record)
            write_json(output / f"progress-{index:03d}.json", record)
            if config["stop_on_invalid_evidence"] and record["claim_valid"] is not True:
                stop = {
                    **planned,
                    "schedule_index": index,
                    "reason": "topic_cleanup_failure"
                    if record.get("failure_stage") == "topic_cleanup"
                    else "experiment_exception"
                    if record["status"] == "failed"
                    else "invalid_claim",
                }
                break
    except BaseException as error:
        interrupted = True
        interruption = {"error_type": type(error).__name__, "message": str(error)[:1024]}
        raise
    finally:
        status = {
            "format_version": 1,
            "scheduled": len(schedule),
            "runs": results,
            "failed": sum(record["status"] == "failed" for record in results),
            "interrupted": interrupted,
            "interruption": interruption,
            "incomplete": len(schedule) - len(results),
            "all_evidence_valid": stop is None
            and len(results) == len(schedule)
            and all(record["claim_valid"] for record in results),
        }
        if stop is not None:
            status.update({"status": "stopped_on_invalid_evidence", "stop": stop})
        write_json(output / "study_status.json", status)
    return status
