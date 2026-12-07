"""One native launch envelope around the existing study harness; no broker CLI."""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path

from ctr_platform.artifacts import file_sha256, write_json

_NATIVE_ENV = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
_INPUT_LIMIT = 4_194_304


def _read_object(path, decoder):
    if path.stat().st_size > _INPUT_LIMIT:
        raise ValueError("native launch input exceeds 4 MiB")
    raw = path.read_bytes()
    if len(raw) > _INPUT_LIMIT:
        raise ValueError("native launch input exceeds 4 MiB")
    return raw, decoder(raw)


def _description(error):
    try:
        text = str(error)[:512]
    except BaseException:
        text = "<message unavailable>"
    return f"{type(error).__name__}: {text}"


def launch_native_study(config_path: Path, broker_capture_path: Path, output_dir: Path) -> dict:
    """Validate, bind a truthful ledger, narrow our mask, and run one study.

    A clean module invocation sets native environment values before its lazy
    project imports. Already loaded libraries cannot be certified retroactively.
    Captured broker observations are provenance, not authenticated freshness or
    idle-host proof. This helper never starts/stops containers or changes cases.
    """
    config_path, broker_capture_path, output = (
        Path(config_path).resolve(),
        Path(broker_capture_path).resolve(),
        Path(output_dir).resolve(),
    )
    if output.exists():
        raise FileExistsError(f"native launch output exists: {output}")
    previous_env = {name: os.environ.get(name) for name in _NATIVE_ENV}
    process = original = observed_union = None
    pin_attempted = output_created = False
    primary = result = None
    try:
        for name in _NATIVE_ENV:
            os.environ[name] = "1"
        # Keep model/native imports after explicit environment configuration.
        import psutil

        from ctr_platform.environment_ledger import (
            _HOST_FIELDS,
            validate_broker_environment,
            validate_native_declared,
        )
        from ctr_platform.experiment import _cpu_mask, _runtime
        from ctr_platform.sampling import _json
        from ctr_platform.study import _configuration, run_study

        config_bytes, raw_config = _read_object(config_path, _json)
        broker_bytes, capture = _read_object(broker_capture_path, _json)
        if raw_config.get("broker_environment_path") is not None:
            raise ValueError("native launch requires an unbound original configuration")
        config, _ = _configuration(config_path)
        resources = capture.get("resources")
        if not isinstance(resources, dict) or "runner" in resources:
            raise ValueError("provide broker-only captured resources, without a runner")
        process = psutil.Process(os.getpid())
        original = process.cpu_affinity()
        source_mask = _cpu_mask(config["source_cpu_ids"], original, "source_cpu_ids")
        worker_mask = _cpu_mask(config["worker_cpu_ids"], original, "worker_cpu_ids")
        if source_mask is None or worker_mask is None:
            raise ValueError("native launch requires explicit source and worker CPU masks")
        union = sorted(set(source_mask) | set(worker_mask))
        runtime = _runtime()
        ledger = copy.deepcopy(capture)
        ledger["format_version"] = 2
        ledger["resources"]["runner"] = {
            "kind": "native_host_affinity",
            "source_cpu_ids": source_mask,
            "worker_cpu_ids": worker_mask,
            "cpu_max": None,
            "memory_max": None,
            "limits_status": "unverified",
            "host": {name: runtime[name] for name in _HOST_FIELDS},
        }
        validate_broker_environment(ledger, config["bootstrap_servers"])
        validate_native_declared(ledger, runtime, source_mask, worker_mask)
        config_hash, broker_hash = (
            hashlib.sha256(config_bytes).hexdigest(),
            hashlib.sha256(broker_bytes).hexdigest(),
        )
        if (
            file_sha256(config_path) != config_hash
            or file_sha256(broker_capture_path) != broker_hash
        ):
            raise ValueError("native launch inputs changed during validation")

        output.mkdir(parents=True)
        output_created = True
        ledger_path = output / "environment.json"
        effective_path = output / "effective-config.json"
        write_json(ledger_path, ledger)
        write_json(effective_path, {**raw_config, "broker_environment_path": str(ledger_path)})
        write_json(
            output / "launch-start.json",
            {
                "format_version": 1,
                "original_config_path": str(config_path),
                "original_config_sha256": config_hash,
                "broker_capture_path": str(broker_capture_path),
                "broker_capture_sha256": broker_hash,
                "environment_sha256": file_sha256(ledger_path),
                "effective_config_sha256": file_sha256(effective_path),
                "original_affinity": original,
                "requested_initial_union": union,
                "native_thread_environment": {name: os.environ[name] for name in _NATIVE_ENV},
                "runtime": runtime,
                "scope": "Own process allowance, not quota, exclusivity, prior-import placement or authenticated broker/idle-host proof; one existing study call.",
            },
        )
        pin_attempted = True
        process.cpu_affinity(union)
        observed_union = process.cpu_affinity()
        if set(observed_union) != set(union):
            raise RuntimeError("native launcher did not retain the requested initial union")
        result = run_study(effective_path, output / "study")
        return result
    except BaseException as error:
        primary = error
        raise
    finally:
        cleanup_errors = []
        restored = None
        restore_error = None
        if pin_attempted:
            try:
                process.cpu_affinity(original)
                restored = set(process.cpu_affinity()) == set(original)
                if not restored:
                    raise RuntimeError("native launcher original affinity was not restored")
            except BaseException as error:
                restored = False
                restore_error = error
                cleanup_errors.append(_description(error))
        if output_created:
            try:
                write_json(
                    output / "launch-complete.json",
                    {
                        "format_version": 1,
                        "status": "completed"
                        if primary is None and not cleanup_errors
                        else "failed",
                        "study_returned": result is not None,
                        "all_evidence_valid": result.get("all_evidence_valid")
                        if isinstance(result, dict)
                        else None,
                        "observed_initial_union": observed_union,
                        "affinity_restored": restored,
                        "primary_error": _description(primary) if primary is not None else None,
                        "cleanup_errors": cleanup_errors,
                        "scope": "Completion is not source/SLO acceptance; inspect the existing study and experiment evidence.",
                    },
                )
            except BaseException as error:
                cleanup_errors.append(_description(error))
                restore_error = restore_error or error
        for name, previous in previous_env.items():
            if previous is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = previous
        if primary is not None and cleanup_errors:
            try:
                primary.add_note("native launch cleanup: " + "; ".join(cleanup_errors))
            except BaseException:
                pass
        if restore_error is not None and primary is None:
            raise restore_error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--broker-capture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = launch_native_study(args.config, args.broker_capture, args.output)
    print(json.dumps({"study_completed": True, "all_evidence_valid": result["all_evidence_valid"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
