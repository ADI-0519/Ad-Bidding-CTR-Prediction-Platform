"""Immutable preparation, development selection and one-shot temporal evaluation."""

import itertools
import json
import os
import re
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path

import numpy as np
import psutil

from ctr_platform.artifacts import file_sha256, write_json
from ctr_platform.data import parse_record, validate_development_splits
from ctr_platform.experiment import _runtime, _source_snapshot
from ctr_platform.model import load_bundle
from ctr_platform.sampling import _manifest

ROLES = ("fit", "tune", "calibrate", "test")


def _protocol(path: Path) -> dict:
    protocol, _, _ = _manifest(path, 1_000_000_000)
    splits = protocol.get("splits")
    if not isinstance(splits, dict) or set(splits) != set(ROLES):
        raise ValueError("protocol requires four explicit role periods")
    assigned = [day for role in ROLES for day in splits[role]]
    if assigned != sorted(set(assigned)) or set(assigned) != {
        x["day"] for x in protocol["selection"]
    }:
        raise ValueError("protocol roles must be nonempty, chronological and disjoint")
    if any(not splits[role] for role in ROLES):
        raise ValueError("each role needs a nonempty day list")
    grid = protocol["xgboost_grid"]
    if set(grid) != {"max_depth", "eta", "min_child_weight"}:
        raise ValueError("unsupported XGBoost grid")
    if (
        len(list(itertools.product(*grid.values())))
        != protocol["max_development_trials"]["xgboost"]
    ):
        raise ValueError("grid size differs from declared trial budget")
    if len(protocol["lr_c"]) != protocol["max_development_trials"]["logistic_regression"]:
        raise ValueError("LR grid differs from declared trial budget")
    return protocol


def _membership(record, protocol: dict) -> tuple[str, str]:
    parts = record.event_id.split("/")
    day = record.event_time.date().isoformat()
    if len(parts) != 4 or parts[0] != "criteo" or parts[1] != day or not parts[3].isdigit():
        raise ValueError("canonical source identity/day mismatch")
    if str(int(parts[3])) != parts[3]:
        raise ValueError("noncanonical source row identity")
    allowed = {
        Path(shard["path"]).name
        for entry in protocol["selection"]
        if entry["day"] == day
        for shard in entry["shards"]
    }
    if parts[2] not in allowed:
        raise ValueError("record is outside declared source shards")
    role = next((name for name in ROLES if day in protocol["splits"][name]), None)
    if role is None:
        raise ValueError("record outside declared role days")
    return role, "/".join(parts[:3])


def prepare_experiment(data: Path, protocol_path: Path, output: Path) -> Path:
    data, protocol_path, output = Path(data), Path(protocol_path), Path(output)
    if output.exists():
        raise FileExistsError("prepared generation already exists")
    protocol = _protocol(protocol_path)
    provenance_path = data.parent / "provenance.json"
    provenance = json.loads(provenance_path.read_bytes())
    input_hash = file_sha256(data)
    if (
        provenance.get("canonical_sha256") != input_hash
        or provenance.get("manifest_sha256") != file_sha256(protocol_path)
        or provenance.get("manifest") != protocol
    ):
        raise ValueError("sample/protocol provenance checksum integrity failure")
    output.mkdir(parents=True)
    (output / "protocol.json").write_bytes(protocol_path.read_bytes())
    seen, shard_counts = set(), Counter()
    counts = Counter()
    previous = None
    with ExitStack() as stack:
        streams = {
            role: stack.enter_context((output / f"{role}.jsonl").open("xb")) for role in ROLES
        }
        digest = sha256()
        with data.open("rb") as source:
            for raw in source:
                digest.update(raw)
                record = parse_record(raw)
                if record.event_id in seen or previous is not None and record.event_time < previous:
                    raise ValueError("duplicate identity or nonchronological source")
                role, shard = _membership(record, protocol)
                seen.add(record.event_id)
                previous = record.event_time
                counts[role] += 1
                shard_counts[shard] += 1
                streams[role].write(raw)
        if digest.hexdigest() != input_hash:
            raise ValueError("source changed during preparation")
    expected = {
        f"criteo/{day['day']}/{Path(shard['path']).name}": shard["rows_to_select"]
        for day in protocol["selection"]
        for shard in day["shards"]
    }
    if shard_counts != expected or len(seen) != protocol["intended_rows"]:
        raise ValueError("source shard counts differ from declared sample")
    manifest = {
        "format_version": 1,
        "protocol": protocol,
        "protocol_sha256": file_sha256(protocol_path),
        "input_sha256": input_hash,
        "provenance_sha256": file_sha256(provenance_path),
        "roles": {
            role: {
                "file": f"{role}.jsonl",
                "count": counts[role],
                "sha256": file_sha256(output / f"{role}.jsonl"),
            }
            for role in ROLES
        },
    }
    path = output / "prepared.json"
    write_json(path, manifest)
    return path


def _prepared(directory: Path) -> tuple[dict, str]:
    raw = (directory / "prepared.json").read_bytes()
    manifest = json.loads(raw)
    if manifest.get("format_version") != 1 or set(manifest.get("roles", {})) != set(ROLES):
        raise ValueError("unsupported prepared generation")
    protocol_path = directory / "protocol.json"
    if (
        file_sha256(protocol_path) != manifest["protocol_sha256"]
        or _protocol(protocol_path) != manifest["protocol"]
    ):
        raise ValueError("prepared protocol checksum mismatch")
    for role, meta in manifest["roles"].items():
        if (
            meta["file"] != f"{role}.jsonl"
            or type(meta["count"]) is not int
            or not 0 < meta["count"] <= 2_000_000
        ):
            raise ValueError("unsafe role path")
    return manifest, sha256(raw).hexdigest()


def _load_role(directory: Path, manifest: dict, role: str):
    meta = manifest["roles"][role]
    path = directory / meta["file"]
    if file_sha256(path) != meta["sha256"]:
        raise ValueError(f"{role} role checksum mismatch")
    rows, seen = [], set()
    digest = sha256()
    with path.open("rb") as source:
        for raw in source:
            digest.update(raw)
            record = parse_record(raw)
            actual, _ = _membership(record, manifest["protocol"])
            if (
                actual != role
                or record.event_id in seen
                or rows
                and record.event_time < rows[-1].event_time
            ):
                raise ValueError("role membership/identity/chronology mismatch")
            seen.add(record.event_id)
            rows.append(record)
            if len(rows) > meta["count"]:
                raise ValueError("role count exceeds declared bound")
    if digest.hexdigest() != meta["sha256"]:
        raise ValueError("role changed during parsing")
    if len(rows) != meta["count"]:
        raise ValueError("role count mismatch")
    return rows


def fit_experiment(prepared_dir: Path, output: Path) -> dict:
    from ctr_platform.training import TrainingConfig, export_bundle, fit_development

    prepared_dir, output = Path(prepared_dir), Path(output)
    if output.exists():
        raise FileExistsError("development output already exists")
    manifest, prepared_hash = _prepared(prepared_dir)
    protocol = manifest["protocol"]
    snapshot = _source_snapshot()
    runtime = _runtime()
    runtime["affinity"] = (
        psutil.Process().cpu_affinity() if hasattr(psutil.Process(), "cpu_affinity") else None
    )
    runtime["native_thread_environment"] = {
        key: os.environ.get(key)
        for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")
    }
    development = {role: _load_role(prepared_dir, manifest, role) for role in ROLES[:3]}
    validate_development_splits(development)
    output.mkdir(parents=True)
    write_json(
        output / "plan.json",
        {
            "prepared_sha256": prepared_hash,
            "protocol": protocol,
            "source_tree": snapshot,
        },
    )

    def progress(event):
        trial = event["trial_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", trial):
            raise ValueError("unsafe trial identity")
        write_json(output / "trials" / f"{trial}.json", event)

    try:
        keys = sorted(protocol["xgboost_grid"])
        grid = [
            dict(zip(keys, values, strict=True))
            for values in itertools.product(*(protocol["xgboost_grid"][key] for key in keys))
        ]
        config = TrainingConfig(
            max_rounds=protocol["xgboost_max_rounds"],
            early_stopping_rounds=protocol["early_stopping_rounds"],
            seed=protocol["seed"],
            threads=1,
        )
        fitted = fit_development(
            development["fit"],
            development["tune"],
            development["calibrate"],
            config,
            lr_cs=tuple(protocol["lr_c"]),
            xgboost_grid=grid,
            cpu_budget_seconds=3600 * protocol["development_cpu_hours_budget"],
            progress_callback=progress,
        )
        export_bundle(fitted, output / "bundle", fitted.report)
        bundle = load_bundle(output / "bundle")
        parity = _api_parity(output / "bundle", bundle, development["calibrate"][:8])
        if (
            snapshot != _source_snapshot()
            or file_sha256(prepared_dir / "prepared.json") != prepared_hash
        ):
            raise ValueError("training source changed during development")
        seal = {
            "format_version": 1,
            "bundle_id": bundle.bundle_id,
            "prepared_sha256": prepared_hash,
            "protocol_sha256": manifest["protocol_sha256"],
            "source_tree": snapshot,
            "development": fitted.report,
            "runtime": runtime,
            "parity": parity,
            "test_metrics_read": False,
        }
        write_json(output / "selection.json", seal)
        write_json(
            output / "selection-complete.json",
            {
                "selection_sha256": file_sha256(output / "selection.json"),
                "bundle_id": bundle.bundle_id,
            },
        )
        return seal
    except Exception as error:
        write_json(
            output / "failure.json",
            {"error": f"{type(error).__name__}: {error}", "test_evaluated": False},
        )
        raise


def _api_parity(path, bundle, records):
    from fastapi.testclient import TestClient

    from ctr_platform.api import create_app
    from ctr_platform.bidding import bid_from_ctr

    with TestClient(create_app(path, timeout_ms=5000)) as client:
        for index, record in enumerate(records):
            expected = float(bundle.predict([record.features])[0])
            request = {"request_id": f"parity-{index}", "features": [record.features]}
            response = client.post("/predict", json=request)
            if (
                response.status_code != 200
                or response.json()["bundle_id"] != bundle.bundle_id
                or response.json()["request_id"] != request["request_id"]
                or response.json()["prediction_count"] != 1
                or abs(response.json()["probabilities"][0] - expected) > 1e-7
            ):
                raise ValueError("offline/API prediction parity failed")
            policy = {
                "value_per_click_micros": 1_000_000,
                "max_bid_cpm_micros": 1_000_000_000,
                "floor_cpm_micros": 0,
            }
            bid = client.post(
                "/bid", json={"request_id": f"bid-{index}", "features": record.features, **policy}
            )
            decision = bid_from_ctr(expected, **policy)
            if (
                bid.status_code != 200
                or bid.json()["bid_cpm_micros"] != decision.bid_cpm_micros
                or abs(bid.json()["ctr"] - expected) > 1e-7
                or bid.json()["bundle_id"] != bundle.bundle_id
                or bid.json()["request_id"] != f"bid-{index}"
                or bid.json()["prediction_count"] != 1
                or bid.json()["reason"] != decision.reason
                or bid.json()["currency"] != "USD"
            ):
                raise ValueError("offline/API bid parity failed")
    return {"calibration_examples": len(records), "tolerance": 1e-7, "http_load_test": False}


def evaluate_experiment(prepared_dir: Path, development_dir: Path, output: Path) -> dict:
    from ctr_platform.evaluation import evaluate_temporal, render_evaluation

    prepared_dir, development_dir, output = map(Path, (prepared_dir, development_dir, output))
    if output.exists():
        raise FileExistsError("evaluation output already exists")
    manifest, prepared_hash = _prepared(prepared_dir)
    selection_path = development_dir / "selection.json"
    selection_raw = selection_path.read_bytes()
    selection_hash = sha256(selection_raw).hexdigest()
    seal = json.loads(selection_raw)
    anchor = json.loads((development_dir / "selection-complete.json").read_bytes())
    if anchor["selection_sha256"] != selection_hash:
        raise ValueError("selection completion checksum mismatch")
    bundle = load_bundle(development_dir / "bundle")
    if (
        seal["bundle_id"] != bundle.bundle_id
        or anchor["bundle_id"] != bundle.bundle_id
        or seal["development"] != json.loads((development_dir / "bundle/report.json").read_bytes())
        or seal["prepared_sha256"] != prepared_hash
        or seal["protocol_sha256"] != manifest["protocol_sha256"]
        or seal["source_tree"] != _source_snapshot()
        or seal["runtime"]["packages"] != _runtime()["packages"]
    ):
        raise ValueError("selection/data/protocol/code seal mismatch")
    claim = {
        "selection_sha256": selection_hash,
        "bundle_id": bundle.bundle_id,
        "test_sha256": manifest["roles"]["test"]["sha256"],
    }
    write_json(prepared_dir / "evaluation-claim.json", claim)
    output.mkdir(parents=True)
    try:
        records = _load_role(prepared_dir, manifest, "test")
        # Chunking bounds the transform's Python-token working set.
        predictions = {
            name: np.empty(len(records), dtype=np.float64)
            for name in ("logistic_regression", "xgboost_raw", "xgboost")
        }
        for start in range(0, len(records), 8192):
            stop = min(start + 8192, len(records))
            matrix = bundle.encoder.transform([record.features for record in records[start:stop]])
            for name, values in predictions.items():
                values[start:stop] = bundle.predict_encoded(matrix, predictor=name)
        predictions["constant"] = np.full(len(records), seal["development"]["fit_prevalence"])
        report = evaluate_temporal(records, predictions)
        report["provenance"] = {
            **claim,
            "protocol_sha256": manifest["protocol_sha256"],
            "input_sha256": manifest["input_sha256"],
            "source_tree": seal["source_tree"],
            "development": seal["development"],
            "parity": seal["parity"],
        }
        write_json(output / "report.json", report)
        render_evaluation(report, output / "figures")
        if (
            seal["source_tree"] != _source_snapshot()
            or file_sha256(selection_path) != claim["selection_sha256"]
            or file_sha256(prepared_dir / "prepared.json") != seal["prepared_sha256"]
        ):
            raise ValueError("evaluation source changed")
        write_json(
            output / "complete.json",
            {
                "report_sha256": file_sha256(output / "report.json"),
                "selection_sha256": claim["selection_sha256"],
            },
        )
        return report
    except Exception as error:
        write_json(
            output / "failure.json",
            {"error": f"{type(error).__name__}: {error}", "holdout_claim_retained": True},
        )
        raise
