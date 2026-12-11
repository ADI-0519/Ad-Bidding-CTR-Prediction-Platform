"""Explicit local commands for acquisition, audited training and serving."""

import argparse
import json
import sys
from pathlib import Path

from ctr_platform.artifacts import write_json
from ctr_platform.data import SplitPlan, load_dataset
from ctr_platform.trace_io import AUDIT_WRITER_MODES


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    clock = commands.add_parser(
        "clock-doctor", help="observe clock coherence; never certify stability"
    )
    clock.add_argument("--output", type=Path, required=True)
    clock.add_argument("--duration-seconds", type=float, default=120)
    clock.add_argument("--sample-rate", type=int, default=500)
    clock.add_argument("--max-samples", type=int, default=100_000)
    clock.add_argument("--max-events", type=int, default=64)
    clock.add_argument("--offset-drop-threshold-ns", type=int, default=100_000)
    capture = commands.add_parser(
        "capture-benchmark", help="profile audit frame capture, not model or Kafka capacity"
    )
    capture.add_argument("--templates", type=Path, required=True)
    capture.add_argument("--output", type=Path, required=True)
    capture.add_argument(
        "--rate",
        type=int,
        default=2500,
        help="Logical rate; physical source/collector frame rates are 2r/r",
    )
    capture.add_argument("--warmup-seconds", type=float, default=5)
    capture.add_argument("--measure-seconds", type=float, default=30)
    capture.add_argument("--audit-writer-mode", choices=AUDIT_WRITER_MODES, default="shared")
    capture.add_argument("--audit-buffer-bytes", type=int, default=8192)
    capture.add_argument(
        "--max-records",
        type=int,
        default=1_000_000,
        help="Total physical frame cap including warm-up",
    )
    capture.add_argument("--profile", action="store_true")
    capture.add_argument(
        "--capture-cpu-spans",
        action="store_true",
        help="pair capture-call wall/thread CPU spans; diagnosis only",
    )
    capture.add_argument(
        "--profile-role", choices=("source", "collector", "actor"), default="source"
    )
    for name in ("ml-prepare", "ml-fit", "ml-evaluate"):
        command = commands.add_parser(name, help="sealed chronological ML evaluation stage")
        command.add_argument("--output", type=Path, required=True)
        if name == "ml-prepare":
            command.add_argument("--data", type=Path, required=True)
            command.add_argument("--protocol", type=Path, required=True)
        else:
            command.add_argument("--prepared", type=Path, required=True)
        if name == "ml-evaluate":
            command.add_argument("--development", type=Path, required=True)
    for name in ("calibration-fit", "calibration-select", "calibration-confirm"):
        command = commands.add_parser(name, help="sealed calibration-only research stage")
        command.add_argument("--protocol", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--data", type=Path, required=name == "calibration-fit")
        if name == "calibration-fit":
            command.add_argument("--historical", type=Path, required=True)
            command.add_argument("--bundle", type=Path, required=True)
        else:
            command.add_argument("--fitted", type=Path, required=True)
        if name == "calibration-confirm":
            command.add_argument("--selection", type=Path, required=True)
    for name in ("frontier-fit", "frontier-confirm", "budget-fit", "budget-confirm"):
        command = commands.add_parser(name, help="sealed model-size research stage")
        command.add_argument("--protocol", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        if name.endswith("-fit"):
            command.add_argument("--prepared", type=Path, required=True)
            command.add_argument("--bundle", type=Path, required=True)
            if name == "budget-fit":
                command.add_argument("--linear-bundle", type=Path, required=True)
        else:
            command.add_argument("--fitted", type=Path, required=True)
            command.add_argument("--data", type=Path)
    diagnose = commands.add_parser(
        "diagnose", help="attribute coarse failure stages in an audited trace"
    )
    diagnose.add_argument("--trace", type=Path, required=True)
    diagnose.add_argument("--summary", type=Path, required=True)
    diagnose.add_argument("--output", type=Path, required=True)
    study = commands.add_parser("study", help="execute a predeclared repeated experiment schedule")
    study.add_argument("--config", type=Path, required=True)
    study.add_argument("--output", type=Path, required=True)
    analyze = commands.add_parser(
        "analyze", help="report every scheduled study case and its uncertainty"
    )
    analyze.add_argument("--study", type=Path, required=True)
    analyze.add_argument("--output", type=Path, required=True)
    analyze.add_argument("--plots", action="store_true")
    acquire = commands.add_parser("acquire", help="download pinned official Criteo day shards")
    acquire.add_argument("--output", type=Path, required=True)
    acquire.add_argument("--rows-per-day", type=int, default=10_000)
    sample = commands.add_parser("sample", help="acquire a frozen label-independent shard sample")
    sample.add_argument("--manifest", type=Path, required=True)
    sample.add_argument("--output", type=Path, required=True)
    sample.add_argument("--max-source-bytes", type=int, default=1_000_000_000)
    for name in ("audit", "train"):
        command = commands.add_parser(name)
        command.add_argument("--data", type=Path, required=True)
        command.add_argument("--splits", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        if name == "train":
            command.add_argument("--rounds", type=int, default=200)
            command.add_argument("--threads", type=int, default=1)
    predict = commands.add_parser("predict", help="score a JSON array of feature dictionaries")
    predict.add_argument("--bundle", type=Path, required=True)
    predict.add_argument("--input", type=Path, required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--bundle", type=Path, required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--max-in-flight", type=int, default=2)
    serve.add_argument("--timeout-ms", type=float, default=100)
    serve.add_argument(
        "--graceful-shutdown-seconds",
        type=int,
        default=5,
        help="Positive whole-second HTTP drain budget; not a native-work exit guarantee",
    )
    serve.add_argument("--access-log", action=argparse.BooleanOptionalAction, default=True)
    for name in ("kafka-init", "worker", "replay", "collect", "experiment"):
        command = commands.add_parser(name)
        command.add_argument("--bootstrap", default="127.0.0.1:9092")
        if name in ("replay", "experiment"):
            command.add_argument("--source-poll-tail-ns", type=int, default=0)
            command.add_argument(
                "--source-encoding-mode", choices=("per_record", "prepared"), default="per_record"
            )
        if name != "experiment":
            command.add_argument("--topic-prefix", required=True)
        if name == "kafka-init":
            command.add_argument("--partitions", type=int, default=12)
        elif name in ("worker", "replay", "experiment"):
            command.add_argument("--bundle", type=Path, required=True)
        if name in ("worker", "experiment"):
            command.add_argument("--batch-size", type=int, default=64)
            command.add_argument("--batch-wait-ms", type=float, default=5)
            command.add_argument(
                "--scoring-mode", choices=("vectorized", "per_record"), default="vectorized"
            )
        if name == "worker":
            command.add_argument("--group-id", required=True)
            command.add_argument("--ack-timeout-s", type=float, default=10)
            command.add_argument("--max-records", type=int)
            command.add_argument("--ready-file", type=Path)
            command.add_argument("--stop-file", type=Path)
            command.add_argument("--diagnostics-file", type=Path)
        if name == "collect":
            command.add_argument("--database", type=Path, required=True)
            command.add_argument("--group-id", required=True)
            command.add_argument("--max-records", type=int)
            command.add_argument("--ready-file", type=Path)
            command.add_argument("--stop-file", type=Path)
        if name == "experiment":
            command.add_argument("--workers", type=int, default=1)
            command.add_argument(
                "--resource-monitor-mode", choices=("thread", "process"), default="thread"
            )
            command.add_argument(
                "--broker-environment",
                "--broker-environment-path",
                dest="broker_environment_path",
                type=Path,
            )
            command.add_argument(
                "--worker-cpu-ids", type=lambda value: [int(item) for item in value.split(",")]
            )
            command.add_argument(
                "--source-cpu-ids", type=lambda value: [int(item) for item in value.split(",")]
            )
        if name in ("replay", "experiment"):
            command.add_argument("--audit-buffer-bytes", type=int, default=8192)
            command.add_argument(
                "--audit-writer-mode", choices=AUDIT_WRITER_MODES, default="shared"
            )
            command.add_argument("--data", type=Path, required=True)
            command.add_argument("--output", type=Path, required=True)
            command.add_argument("--rate", type=int, default=2000)
            command.add_argument("--warmup-seconds", type=float, default=3)
            command.add_argument("--measure-seconds", type=float, default=10)
            command.add_argument("--drain-seconds", type=float, default=5)
            command.add_argument("--ttl-ms", type=float, default=250)
            command.add_argument("--max-records", type=int, default=1_000_000)
    return parser


def _role_acquisition(protocol_path: Path, role: str, output: Path):
    """Return metadata-bound acquisition; only the staged controller invokes it."""
    protocol = json.loads(protocol_path.read_bytes())
    manifest = protocol_path.parent / protocol["role_manifests"][role]["path"]

    def acquire():
        from ctr_platform.sampling import sample_manifest

        return sample_manifest(
            manifest, output / "source", max_source_bytes=protocol["max_source_bytes"]
        )

    return acquire


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "clock-doctor":
            from ctr_platform.clock_diagnostic import run_clock_diagnostic

            report = run_clock_diagnostic(
                args.output,
                duration_seconds=args.duration_seconds,
                sample_rate=args.sample_rate,
                max_samples=args.max_samples,
                max_events=args.max_events,
                offset_drop_threshold_ns=args.offset_drop_threshold_ns,
            )
            print(
                json.dumps(
                    {
                        "output": str(args.output),
                        "status": report["status"],
                        "samples": report["samples"],
                        "completed": report["completed"],
                        "clock_stability_certified": False,
                    }
                )
            )
            return 0 if report["status"] == "no_anomalies_observed" else 1
        elif args.command == "capture-benchmark":
            from ctr_platform.capture_benchmark import run_capture_benchmark

            report = run_capture_benchmark(
                args.templates,
                args.output,
                rate=args.rate,
                warmup_seconds=args.warmup_seconds,
                measure_seconds=args.measure_seconds,
                audit_writer_mode=args.audit_writer_mode,
                audit_buffer_bytes=args.audit_buffer_bytes,
                max_records=args.max_records,
                profile=args.profile,
                profile_role=args.profile_role,
                capture_cpu_spans=args.capture_cpu_spans,
            )
            print(
                json.dumps(
                    {
                        "output": str(args.output),
                        "capture_valid": report["capture_valid"],
                        "service_rate_evidence_valid": report["service_rate_evidence_valid"],
                    }
                )
            )
            return 0 if report["capture_valid"] else 1
        elif args.command.startswith(("frontier-", "budget-")):
            if args.command.startswith("frontier-"):
                from ctr_platform.model_frontier import confirm_frontier as confirm_stage
                from ctr_platform.model_frontier import fit_frontier as fit_stage
            else:
                from ctr_platform.budget_study import confirm_budget_study as confirm_stage
                from ctr_platform.budget_study import fit_budget_study as fit_stage

            if args.command.endswith("-fit"):
                references = [args.protocol, args.prepared, args.bundle]
                if args.command == "budget-fit":
                    references.append(args.linear_bundle)
                fit_stage(*references, args.output)
            else:
                acquire_data = (
                    _role_acquisition(args.protocol, "confirmation", args.output)
                    if args.data is None
                    else None
                )
                confirm_stage(
                    args.protocol, args.data, args.fitted, args.output, acquire_data=acquire_data
                )
            print(json.dumps({"stage": args.command, "output": str(args.output)}))
        elif args.command.startswith("calibration-"):
            from ctr_platform.calibration_study import (
                confirm_calibration_study,
                fit_calibration_study,
                select_calibration_study,
            )

            if args.command == "calibration-fit":
                fit_calibration_study(
                    args.protocol, args.data, args.historical, args.bundle, args.output
                )
            else:
                role = "selection" if args.command == "calibration-select" else "confirmation"
                acquire_data = (
                    _role_acquisition(args.protocol, role, args.output)
                    if args.data is None
                    else None
                )

                if role == "selection":
                    select_calibration_study(
                        args.protocol,
                        args.data,
                        args.fitted,
                        args.output,
                        acquire_data=acquire_data,
                    )
                else:
                    confirm_calibration_study(
                        args.protocol,
                        args.data,
                        args.fitted,
                        args.selection,
                        args.output,
                        acquire_data=acquire_data,
                    )
            print(json.dumps({"stage": args.command, "output": str(args.output)}))
        elif args.command.startswith("ml-"):
            from ctr_platform.ml_experiment import (
                evaluate_experiment,
                fit_experiment,
                prepare_experiment,
            )

            if args.command == "ml-prepare":
                prepare_experiment(args.data, args.protocol, args.output)
            elif args.command == "ml-fit":
                fit_experiment(args.prepared, args.output)
            else:
                evaluate_experiment(args.prepared, args.development, args.output)
            print(json.dumps({"stage": args.command, "output": str(args.output)}))
        elif args.command == "diagnose":
            from ctr_platform.trace_diagnostics import diagnose_trace

            write_json(args.output, diagnose_trace(args.trace, args.summary))
            print(json.dumps({"output": str(args.output)}))
        elif args.command == "analyze":
            from ctr_platform.analysis import analyze_study, render_study

            report = analyze_study(args.study, args.output)
            if args.plots:
                render_study(report, args.output)
            print(
                json.dumps({"output": str(args.output), "cases": list(report["cases"])}, indent=2)
            )
        elif args.command == "study":
            from ctr_platform.study import run_study

            status = run_study(args.config, args.output)
            print(
                json.dumps(
                    {
                        key: status[key]
                        for key in ("scheduled", "failed", "incomplete", "all_evidence_valid")
                    },
                    indent=2,
                )
            )
            return 1 if status["failed"] else 0
        elif args.command == "sample":
            from ctr_platform.sampling import sample_manifest

            print(
                sample_manifest(args.manifest, args.output, max_source_bytes=args.max_source_bytes)
            )
        elif args.command == "acquire":
            from ctr_platform.acquire import acquire_criteo

            print(acquire_criteo(args.output, args.rows_per_day))
        elif args.command in ("audit", "train"):
            plan = SplitPlan(**json.loads(args.splits.read_text(encoding="utf-8")))
            dataset = load_dataset(args.data, plan)
            provenance_path = args.data.parent / "provenance.json"
            if provenance_path.exists():
                provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
                if provenance.get("canonical_sha256") != dataset.manifest["input_sha256"]:
                    raise ValueError("source provenance checksum does not match audited data")
                dataset.manifest["source_provenance"] = provenance
            if args.command == "audit":
                write_json(args.output, dataset.manifest)
                print(args.output)
            else:
                from ctr_platform.training import TrainingConfig, train

                report = train(
                    dataset.splits,
                    dataset.manifest,
                    args.output,
                    TrainingConfig(max_rounds=args.rounds, threads=args.threads),
                )
                print(
                    json.dumps(
                        {
                            "output": str(args.output),
                            "test_log_loss": {
                                name: metrics["log_loss"]
                                for name, metrics in report["test_metrics"].items()
                            },
                        },
                        indent=2,
                    )
                )
        elif args.command == "predict":
            from ctr_platform.model import load_bundle

            bundle = load_bundle(args.bundle)
            rows = json.loads(args.input.read_text(encoding="utf-8"))
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError("prediction input must be an array of feature objects")
            probabilities = bundle.predict(rows).tolist()
            print(
                json.dumps(
                    {
                        "bundle_id": bundle.bundle_id,
                        "prediction_count": len(probabilities),
                        "probabilities": probabilities,
                    },
                    allow_nan=False,
                )
            )
        elif args.command == "kafka-init":
            from ctr_platform.kafka import TopicSet, create_topics

            create_topics(
                args.bootstrap, TopicSet.named(args.topic_prefix), partitions=args.partitions
            )
            print(json.dumps({"topic_prefix": args.topic_prefix, "partitions": args.partitions}))
        elif args.command == "worker":
            from dataclasses import asdict

            from ctr_platform.kafka import TopicSet
            from ctr_platform.worker import WorkerConfig, run_worker

            topics = TopicSet.named(args.topic_prefix)
            stats = run_worker(
                args.bundle,
                WorkerConfig(
                    args.bootstrap,
                    args.group_id,
                    topics.input,
                    topics.output,
                    topics.dlq,
                    args.batch_size,
                    args.batch_wait_ms,
                    args.ack_timeout_s,
                    scoring_mode=args.scoring_mode,
                ),
                max_records=args.max_records,
                ready_file=args.ready_file,
                stop_file=args.stop_file,
                diagnostics_path=args.diagnostics_file,
            )
            print(json.dumps(asdict(stats)))
        elif args.command == "collect":
            from ctr_platform.collector import run_collector
            from ctr_platform.kafka import TopicSet

            count = run_collector(
                args.database,
                args.bootstrap,
                args.group_id,
                TopicSet.named(args.topic_prefix).output,
                max_records=args.max_records,
                ready_file=args.ready_file,
                stop_file=args.stop_file,
            )
            print(json.dumps({"processed_deliveries": count, "database": str(args.database)}))
        elif args.command in ("replay", "experiment"):
            from ctr_platform.benchmark import run_benchmark
            from ctr_platform.experiment import run_experiment
            from ctr_platform.kafka import TopicSet

            options = {
                "rate": args.rate,
                "warmup_seconds": args.warmup_seconds,
                "measure_seconds": args.measure_seconds,
                "drain_seconds": args.drain_seconds,
                "ttl_ms": args.ttl_ms,
                "max_records": args.max_records,
                "audit_writer_mode": args.audit_writer_mode,
                "audit_buffer_bytes": args.audit_buffer_bytes,
                "source_encoding_mode": args.source_encoding_mode,
                "source_poll_tail_ns": args.source_poll_tail_ns,
            }
            if args.command == "replay":
                topics = TopicSet.named(args.topic_prefix)
                summary = run_benchmark(
                    args.data,
                    args.bundle,
                    args.bootstrap,
                    topics.input,
                    topics.output,
                    args.output,
                    **options,
                )
            else:
                summary = run_experiment(
                    args.data,
                    args.bundle,
                    args.output,
                    bootstrap_servers=args.bootstrap,
                    workers=args.workers,
                    batch_size=args.batch_size,
                    batch_wait_ms=args.batch_wait_ms,
                    scoring_mode=args.scoring_mode,
                    worker_cpu_ids=args.worker_cpu_ids,
                    source_cpu_ids=args.source_cpu_ids,
                    broker_environment_path=args.broker_environment_path,
                    resource_monitor_mode=args.resource_monitor_mode,
                    **options,
                )
            print(
                json.dumps(
                    {
                        "output": str(args.output),
                        "claim_valid": summary["claim_valid"],
                        "rates_per_second": summary["rates_per_second"],
                        "latency_ms": summary["latency_ms"],
                    },
                    indent=2,
                )
            )
        elif args.command == "serve":
            if args.graceful_shutdown_seconds <= 0:
                raise ValueError("graceful shutdown seconds must be positive")
            import uvicorn

            from ctr_platform.api import create_app

            app = create_app(
                args.bundle, max_in_flight=args.max_in_flight, timeout_ms=args.timeout_ms
            )
            uvicorn.run(
                app,
                host=args.host,
                port=args.port,
                access_log=args.access_log,
                timeout_graceful_shutdown=args.graceful_shutdown_seconds,
            )
    except (ValueError, TypeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0
