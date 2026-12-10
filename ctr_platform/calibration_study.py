"""Fixed-base calibration fits with sealed selection and one-shot confirmation."""

import os
import time
from collections import Counter
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

import numpy as np

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.calibration import FIT_SETTINGS, CalibrationMap, fit_calibrator
from ctr_platform.data import parse_record
from ctr_platform.evaluation import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    _source_identity,
    evaluate_temporal,
)
from ctr_platform.experiment import _runtime, _source_snapshot
from ctr_platform.ml_experiment import _api_parity, _prepared
from ctr_platform.model import ARTIFACT_FILES, export_calibrated_bundle, load_bundle
from ctr_platform.sampling import SAMPLER_VERSION, _digest, _integer, _json, _manifest
from ctr_platform.training import evaluate

ROLES = ("calibration", "selection", "confirmation")
METHODS = ("sigmoid", "isotonic", "beta")
CANDIDATES = ("raw",) + tuple(
    f"{window}_{method}" for window in ("recent", "pooled") for method in METHODS
)
THREAD_ENVIRONMENT = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")


def _metadata_bytes(path: Path) -> bytes:
    with Path(path).open("rb") as stream:
        raw = stream.read(8_388_609)
    if len(raw) > 8_388_608:
        raise ValueError("calibration metadata exceeds 8 MiB")
    return raw


def _read(path: Path) -> dict:
    return _json(_metadata_bytes(path))


def _checked_metadata(path: Path, expected_hash: str):
    raw = _metadata_bytes(path)
    if sha256(raw).hexdigest() != expected_hash:
        raise ValueError("metadata checksum mismatch")
    return _json(raw)


def _protocol(path: Path) -> tuple[dict, dict[str, dict], str]:
    raw = _metadata_bytes(path)
    protocol = _json(raw)
    if type(protocol.get("protocol_version")) is not int or protocol["protocol_version"] != 1:
        raise ValueError("unsupported calibration protocol")
    if protocol.get("methods") != list(METHODS) or protocol.get("candidate_order") != list(
        CANDIDATES
    ):
        raise ValueError("calibration family/order differs from the fixed six-fit protocol")
    if protocol.get("fit_settings") != dict(FIT_SETTINGS):
        raise ValueError("declared calibration solver settings differ from implementation")
    if (
        protocol.get("fit_attempts", 6) != 6
        or protocol.get("selection_metric", "log_loss") != "log_loss"
    ):
        raise ValueError("study requires six fits and log-loss selection")
    bootstrap = protocol.get("bootstrap", {})
    if (
        not isinstance(bootstrap, dict)
        or bootstrap.get("resamples", BOOTSTRAP_RESAMPLES) != BOOTSTRAP_RESAMPLES
        or bootstrap.get("seed", BOOTSTRAP_SEED) != BOOTSTRAP_SEED
    ):
        raise ValueError("declared bootstrap differs from the shared evaluation protocol")
    source_budget = _integer(protocol.get("max_source_bytes", 1_000_000_000), "source byte budget")
    if source_budget > 1_000_000_000:
        raise ValueError("calibration source budget exceeds 1 GB")
    _integer(protocol.get("seed"), "study seed", 0)
    _integer(protocol.get("cpu_budget_seconds"), "study CPU budget")
    if protocol["cpu_budget_seconds"] > 3600:
        raise ValueError("calibration CPU budget exceeds one hour")
    window = _integer(protocol.get("window_rows"), "calibration window count")
    half = _integer(protocol.get("historical_subset_count"), "historical subset count")
    if protocol.get("calibration_subset_count") != half or 2 * half != window:
        raise ValueError("calibration windows must have identical declared row budgets")
    if protocol.get("selection_tie_tolerance", 0.0) != 0.0:
        raise ValueError("selection requires exact ties and raw-first order")
    roles = protocol.get("roles")
    if not isinstance(roles, dict) or set(roles) != set(ROLES):
        raise ValueError("three explicit calibration/selection/confirmation roles required")
    days = [day for role in ROLES for day in roles[role]]
    if any(
        not isinstance(roles[role], list) or not roles[role] for role in ROLES
    ) or days != sorted(set(days)):
        raise ValueError("role partition labels must be ordered, nonempty and disjoint")
    full = protocol["sampling_manifest"]
    if {entry["day"] for entry in full["selection"]} != set(days):
        raise ValueError("sampling selection does not match role partition labels")
    manifests = {}
    for role in ROLES:
        meta = protocol["role_manifests"][role]
        manifest_path = path.parent / meta["path"]
        expected = _digest(meta["sha256"], "role manifest SHA256")
        manifest, manifest_hash, _shards = _manifest(manifest_path, source_budget)
        if manifest_hash != expected or protocol["role_manifest_sha256"][role] != expected:
            raise ValueError("role manifest checksum mismatch")
        selected = [entry for entry in full["selection"] if entry["day"] in roles[role]]
        if manifest["selection"] != selected or any(
            manifest[key] != full[key] or manifest[key] != protocol[key]
            for key in ("source", "revision", "seed")
        ):
            raise ValueError("role manifest differs from the frozen full-source subview")
        manifests[role] = manifest
    if manifests["calibration"]["intended_rows"] != window:
        raise ValueError("new calibration role differs from the declared window budget")
    if sum(m["selected_source_bytes"] for m in manifests.values()) != full["selected_source_bytes"]:
        raise ValueError("full selected-source byte total mismatch")
    if full["selected_source_bytes"] > source_budget:
        raise ValueError("total source selection exceeds the declared byte budget")
    if sum(m["intended_rows"] for m in manifests.values()) != full["intended_rows"]:
        raise ValueError("full intended-row total mismatch")
    historical = protocol["historical"]
    if historical["day"] in days or historical["day"] >= days[0]:
        raise ValueError("historical calibration must precede all new roles")
    if _integer(historical["count"], "historical calibration count") < half:
        raise ValueError("historical calibration subset exceeds isolated role")
    return protocol, manifests, sha256(raw).hexdigest()


def _load_records(path: Path, manifest: dict, expected_hash: str):
    if file_sha256(path) != expected_hash:
        raise ValueError("canonical role checksum mismatch")
    expected = {
        f"criteo/{entry['day']}/{Path(shard['path']).name}": shard["rows_to_select"]
        for entry in manifest["selection"]
        for shard in entry["shards"]
    }
    records, seen, counts = [], set(), Counter()
    digest = sha256()
    with path.open("rb") as stream:
        for raw in stream:
            digest.update(raw)
            record = parse_record(raw)
            _day, shard = _source_identity(record)
            if (
                record.event_id in seen
                or shard not in expected
                or records
                and record.event_time < records[-1].event_time
            ):
                raise ValueError("canonical role identity/duplicate/order mismatch")
            seen.add(record.event_id)
            counts[shard] += 1
            if counts[shard] > expected[shard]:
                raise ValueError("canonical role exceeds declared shard count")
            records.append(record)
    if digest.hexdigest() != expected_hash:
        raise ValueError("canonical role changed during parsing")
    if counts != expected:
        raise ValueError("canonical role shard counts differ from manifest")
    return records


def _acquired_role(path: Path, manifest: dict, protocol: dict, role: str):
    provenance = _read(path.parent / "provenance.json")
    if (
        provenance.get("sampler_version") != SAMPLER_VERSION
        or provenance.get("manifest") != manifest
        or provenance.get("manifest_sha256") != protocol["role_manifest_sha256"][role]
        or provenance.get("total_rows") != manifest["intended_rows"]
    ):
        raise ValueError("canonical role provenance differs from frozen acquisition manifest")
    expected = _digest(provenance.get("canonical_sha256"), "canonical role hash")
    return _load_records(path, manifest, expected), expected


def _historical(path: Path, protocol: dict, base_path: Path):
    old, prepared_hash = _prepared(path.parent)
    declared = protocol["historical"]
    role = old["roles"]["calibrate"]
    if (
        prepared_hash != declared["prepared_manifest_sha256"]
        or role["sha256"] != declared["sha256"]
        or role["count"] != declared["count"]
        or path.name != role["file"]
        or old["protocol"]["splits"]["calibrate"] != [declared["day"]]
        or any(
            declared["day"] in old["protocol"]["splits"][name] for name in ("fit", "tune", "test")
        )
    ):
        raise ValueError("historical calibration role isolation/checksum mismatch")
    selection_path = base_path.parent / "selection.json"
    anchor_path = base_path.parent / "selection-complete.json"
    selection = _checked_metadata(selection_path, protocol["base_selection_sha256"])
    anchor = _checked_metadata(anchor_path, protocol["base_selection_complete_sha256"])
    bundle = load_bundle(base_path)
    if (
        file_sha256(base_path / "manifest.json") != protocol["base_bundle_manifest_sha256"]
        or anchor["selection_sha256"] != protocol["base_selection_sha256"]
        or anchor["bundle_id"] != bundle.bundle_id
        or selection["bundle_id"] != bundle.bundle_id
        or selection["prepared_sha256"] != prepared_hash
        or selection["protocol_sha256"] != old["protocol_sha256"]
    ):
        raise ValueError("base bundle/calibration-role lineage seal mismatch")
    selected = [entry for entry in old["protocol"]["selection"] if entry["day"] == declared["day"]]
    allowed = {shard["path"] for entry in selected for shard in entry["shards"]}
    if allowed != set(declared["allowed_shards"]):
        raise ValueError("historical source shard membership mismatch")
    records = _load_records(path, {"selection": selected}, declared["sha256"])
    return bundle, records


def _runtime_seal():
    environment = {name: os.environ.get(name) for name in THREAD_ENVIRONMENT}
    if any(value != "1" for value in environment.values()):
        raise ValueError("start the study process with OMP/MKL/OPENBLAS native threads set to 1")
    runtime = _runtime()
    return {
        **{key: runtime[key] for key in ("packages", "python", "executable", "platform")},
        "native_thread_environment": environment,
    }


def _stage(directory: Path, name: str) -> tuple[dict, str]:
    path = directory / (name + ".json")
    raw = _metadata_bytes(path)
    digest = sha256(raw).hexdigest()
    if _read(directory / (name + "-complete.json"))["stage_sha256"] != digest:
        raise ValueError("stage completion checksum mismatch")
    return _json(raw), digest


def _publish(directory: Path, name: str, report: dict):
    write_json(directory / (name + ".json"), report)
    write_json(
        directory / (name + "-complete.json"),
        {"stage_sha256": file_sha256(directory / (name + ".json"))},
    )


def _seal_inputs(paths):
    return [{"path": str(path.resolve()), "sha256": file_sha256(path)} for path in paths]


def _verify_inputs(entries):
    for entry in entries:
        if file_sha256(Path(entry["path"])) != entry["sha256"]:
            raise ValueError("study input checksum/seal changed")


def _artifact_seals(directory: Path):
    expected = {
        f"bundles/{name}/{filename}"
        for name in CANDIDATES
        for filename in (*ARTIFACT_FILES, "manifest.json")
    } | {f"trials/{name}{suffix}.json" for name in CANDIDATES[1:] for suffix in ("", "-started")}
    actual = {
        path.relative_to(directory).as_posix()
        for folder in (directory / "bundles", directory / "trials")
        for path in folder.rglob("*")
        if path.is_file()
    }
    if actual != expected:
        raise ValueError("candidate/trial artifact inventory mismatch")
    seals = {}
    for relative in sorted(expected):
        path = directory / relative
        if not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError("candidate artifact escapes its generation")
        seals[relative] = {"bytes": path.stat().st_size, "sha256": file_sha256(path)}
    for name in CANDIDATES:
        prefix = f"bundles/{name}/"
        manifest = _checked_metadata(
            directory / prefix / "manifest.json", seals[prefix + "manifest.json"]["sha256"]
        )
        if set(manifest.get("files", {})) != set(ARTIFACT_FILES):
            raise ValueError("candidate artifact manifest inventory mismatch")
        if any(
            seals[prefix + filename]["sha256"] != digest
            for filename, digest in manifest["files"].items()
        ):
            raise ValueError("candidate artifact manifest checksum mismatch")
    return seals


def _verify_fit(protocol_path: Path, directory: Path, *, load_assets=True):
    protocol, manifests, protocol_hash = _protocol(protocol_path)
    report, digest = _stage(directory, "fit")
    if (
        report["protocol_sha256"] != protocol_hash
        or report["source_tree"] != _source_snapshot()
        or report["runtime"] != _runtime_seal()
    ):
        raise ValueError("fit protocol/code/runtime seal changed")
    if _artifact_seals(directory) != report["files"]:
        raise ValueError("candidate artifact checksum/seal changed")
    _verify_inputs(report["data_inputs"])
    base_path = Path(report["base_bundle_path"])
    if file_sha256(base_path / "manifest.json") != protocol["base_bundle_manifest_sha256"]:
        raise ValueError("base bundle seal changed")
    if not load_assets:
        return protocol, manifests, report, digest, None, None
    base = load_bundle(base_path)
    maps = {}
    for name in CANDIDATES:
        meta = report["candidates"][name]
        if meta["path"] != f"bundles/{name}":
            raise ValueError("candidate path differs from its declared identity")
        path = directory / meta["path"]
        manifest = _checked_metadata(path / "manifest.json", meta["manifest_sha256"])
        if sha256(canonical_json(manifest)).hexdigest() != meta["bundle_id"]:
            raise ValueError("candidate bundle identity changed")
        maps[name] = CalibrationMap.from_dict(
            _checked_metadata(path / "calibrator.json", manifest["files"]["calibrator.json"])
        )
        expected_method = "raw" if name == "raw" else name.split("_", 1)[1]
        if maps[name].method != expected_method:
            raise ValueError("candidate calibrator method differs from its declared family")
    return protocol, manifests, report, digest, base, maps


def _subset(records, count, seed):
    chosen = {
        record.event_id
        for record in sorted(
            records, key=lambda r: (sha256(f"{seed}:{r.event_id}".encode()).digest(), r.event_id)
        )[:count]
    }
    return [index for index, record in enumerate(records) if record.event_id in chosen]


def _margins(bundle, records):
    values = np.empty(len(records), dtype=np.float64)
    for start in range(0, len(records), 8192):
        rows = records[start : start + 8192]
        values[start : start + len(rows)] = bundle.predict_margins_encoded(
            bundle.encoder.transform([r.features for r in rows])
        )
    return values


def _predictions(bundle, maps, records):
    predictions = {
        name: np.empty(len(records), dtype=np.float64)
        for name in (*CANDIDATES, "historical_sigmoid", "logistic_regression")
    }
    historical = CalibrationMap("sigmoid", (bundle.calibration_slope, bundle.calibration_intercept))
    for start in range(0, len(records), 8192):
        rows = records[start : start + 8192]
        matrix = bundle.encoder.transform([record.features for record in rows])
        margins = bundle.predict_margins_encoded(matrix)
        for name, mapping in {**maps, "historical_sigmoid": historical}.items():
            predictions[name][start : start + len(rows)] = mapping.predict(margins)
        predictions["logistic_regression"][start : start + len(rows)] = bundle.predict_encoded(
            matrix, predictor="logistic_regression"
        )
    return predictions


def _data_reader(path, acquire_data):
    if (path is None) == (acquire_data is None):
        raise ValueError("provide exactly one role path or acquisition callback")
    return lambda: Path(acquire_data() if acquire_data is not None else path)


def _failure(output: Path, error: BaseException):
    try:
        write_json(
            output / "failure.json",
            {
                "error_type": type(error).__name__,
                "error": str(error)[:4096],
                "stage_claim_retained": True,
            },
        )
    except BaseException as reporting_error:
        if isinstance(error, Exception) and not isinstance(reporting_error, Exception):
            raise reporting_error from error
        error.add_note(f"Failure receipt also failed: {type(reporting_error).__name__}")


def fit_calibration_study(
    protocol_path: Path,
    fit_data_path: Path,
    historical_calibration_path: Path,
    base_bundle_path: Path,
    output: Path,
) -> dict:
    protocol_path, fit_data_path, historical_calibration_path, base_bundle_path, output = map(
        Path, (protocol_path, fit_data_path, historical_calibration_path, base_bundle_path, output)
    )
    if output.exists():
        raise FileExistsError("calibration fit generation already exists")
    protocol, manifests, protocol_hash = _protocol(protocol_path)
    snapshot, runtime = _source_snapshot(), _runtime_seal()
    output.mkdir(parents=True)
    started = time.process_time()
    try:
        input_seals = _seal_inputs(
            (
                fit_data_path,
                fit_data_path.parent / "provenance.json",
                historical_calibration_path,
                historical_calibration_path.parent / "prepared.json",
                historical_calibration_path.parent / "protocol.json",
                base_bundle_path / "manifest.json",
                base_bundle_path.parent / "selection.json",
                base_bundle_path.parent / "selection-complete.json",
            )
        )
        bundle, old = _historical(historical_calibration_path, protocol, base_bundle_path)
        recent, input_hash = _acquired_role(
            fit_data_path, manifests["calibration"], protocol, "calibration"
        )
        old_indices = _subset(old, protocol["historical_subset_count"], protocol["seed"])
        recent_indices = _subset(recent, protocol["calibration_subset_count"], protocol["seed"])
        old_sample = [old[index] for index in old_indices]
        recent_margins = _margins(bundle, recent)
        old_margins = _margins(bundle, old_sample)
        recent_labels = np.asarray([record.label for record in recent], dtype=np.int32)
        windows = {
            "recent": (recent_margins, recent_labels, recent),
            "pooled": (
                np.concatenate((old_margins, recent_margins[recent_indices])),
                np.concatenate(
                    (
                        np.asarray([r.label for r in old_sample], dtype=np.int32),
                        recent_labels[recent_indices],
                    )
                ),
                old_sample + [recent[index] for index in recent_indices],
            ),
        }
        trials, candidates = [], {}
        for name in CANDIDATES:
            if time.process_time() - started > protocol["cpu_budget_seconds"]:
                raise TimeoutError("calibration cumulative CPU budget exhausted")
            window, method = name.split("_", 1) if name != "raw" else ("recent", "raw")
            margins, labels, records = windows[window]
            before = time.process_time()
            if name != "raw":
                write_json(
                    output / "trials" / (name + "-started.json"),
                    {"candidate": name, "method": method, "window": window},
                )
            try:
                mapping = (
                    CalibrationMap("raw")
                    if name == "raw"
                    else fit_calibrator(method, margins, labels)
                )
                if mapping.method != method:
                    raise ValueError("calibration fitter returned a different method")
            except BaseException as error:
                write_json(
                    output / "trials" / (name + "-failed.json"),
                    {
                        "candidate": name,
                        "error_type": type(error).__name__,
                        "error": str(error)[:4096],
                    },
                )
                raise
            elapsed = time.process_time() - before
            if time.process_time() - started > protocol["cpu_budget_seconds"]:
                raise TimeoutError("calibration cumulative CPU budget exhausted after fit")
            if name != "raw":
                trial = {
                    "candidate": name,
                    "method": method,
                    "window": window,
                    "process_cpu_seconds": elapsed,
                    "count": len(records),
                    "positive_count": int(labels.sum()),
                    "ids_sha256": sha256(canonical_json([r.event_id for r in records])).hexdigest(),
                }
                write_json(output / "trials" / (name + ".json"), trial)
                trials.append(trial)
            path = output / "bundles" / name
            export_calibrated_bundle(
                base_bundle_path,
                mapping,
                path,
                {
                    "candidate": name,
                    "frozen_base_bundle_id": bundle.bundle_id,
                    "calibration_method": method,
                    "window": window,
                },
            )
            candidate = load_bundle(path)
            sample = [r.features for r in records[:8]]
            expected = mapping.predict(margins[: len(sample)])
            if not np.allclose(
                candidate.predict(sample), expected, rtol=0, atol=1e-7
            ) or not np.allclose(
                candidate.predict_encoded(candidate.encoder.transform(sample)),
                expected,
                rtol=0,
                atol=1e-7,
            ):
                raise ValueError("calibration map/bundle prediction parity failed")
            _api_parity(path, candidate, records[:8])
            candidates[name] = {
                "path": path.relative_to(output).as_posix(),
                "bundle_id": candidate.bundle_id,
                "manifest_sha256": file_sha256(path / "manifest.json"),
            }
        if (
            snapshot != _source_snapshot()
            or runtime != _runtime_seal()
            or len(trials) != 6
            or file_sha256(protocol_path) != protocol_hash
        ):
            raise ValueError("calibration code/runtime changed or fit accounting incomplete")
        if time.process_time() - started > protocol["cpu_budget_seconds"]:
            raise TimeoutError("calibration cumulative CPU budget exhausted before sealing")
        _verify_inputs(input_seals)
        files = _artifact_seals(output)
        report = {
            "format_version": 1,
            "protocol_sha256": protocol_hash,
            "source_tree": snapshot,
            "runtime": runtime,
            "base_bundle_path": str(base_bundle_path.resolve()),
            "base_bundle_id": bundle.bundle_id,
            "input_sha256": input_hash,
            "historical_sha256": protocol["historical"]["sha256"],
            "data_inputs": input_seals,
            "fit_settings": dict(FIT_SETTINGS),
            "trials": trials,
            "candidates": candidates,
            "files": files,
            "process_cpu_seconds": time.process_time() - started,
            "selection_records_read": False,
            "confirmation_records_read": False,
        }
        _publish(output, "fit", report)
        return report
    except BaseException as error:
        _failure(output, error)
        raise


def select_calibration_study(
    protocol_path: Path,
    selection_data_path: Path | None,
    fitted_dir: Path,
    output: Path,
    *,
    acquire_data: Callable[[], Path] | None = None,
) -> dict:
    protocol_path, fitted_dir, output = map(Path, (protocol_path, fitted_dir, output))
    if output.exists():
        raise FileExistsError("calibration selection generation already exists")
    get_data = _data_reader(selection_data_path, acquire_data)
    protocol, manifests, fit, fit_hash, base, maps = _verify_fit(protocol_path, fitted_dir)
    write_json(
        fitted_dir / "selection-claim.json",
        {"fit_sha256": fit_hash, "protocol_sha256": fit["protocol_sha256"]},
    )
    output.mkdir(parents=True)
    try:
        path = get_data()
        input_seals = _seal_inputs((path, path.parent / "provenance.json"))
        records, input_hash = _acquired_role(path, manifests["selection"], protocol, "selection")
        predictions = _predictions(base, maps, records)
        labels = np.asarray([r.label for r in records], dtype=np.int32)
        metrics = {name: evaluate(labels, values) for name, values in predictions.items()}
        selected = min(CANDIDATES, key=lambda name: metrics[name]["log_loss"])
        _verify_fit(protocol_path, fitted_dir, load_assets=False)
        _verify_inputs(input_seals)
        report = {
            "format_version": 1,
            "protocol_sha256": fit["protocol_sha256"],
            "fit_sha256": fit_hash,
            "source_tree": fit["source_tree"],
            "runtime": fit["runtime"],
            "candidate_order": list(CANDIDATES),
            "selected_candidate": selected,
            "metrics": metrics,
            "selection_input_sha256": input_hash,
            "data_inputs": input_seals,
            "confirmation_records_read": False,
        }
        _publish(output, "selection", report)
        return report
    except BaseException as error:
        _failure(output, error)
        raise


def confirm_calibration_study(
    protocol_path: Path,
    confirmation_data_path: Path | None,
    fitted_dir: Path,
    selection_dir: Path,
    output: Path,
    *,
    acquire_data: Callable[[], Path] | None = None,
) -> dict:
    protocol_path, fitted_dir, selection_dir, output = map(
        Path, (protocol_path, fitted_dir, selection_dir, output)
    )
    if output.exists():
        raise FileExistsError("calibration confirmation output already exists")
    get_data = _data_reader(confirmation_data_path, acquire_data)
    protocol, manifests, fit, fit_hash, base, maps = _verify_fit(protocol_path, fitted_dir)
    selection, selection_hash = _stage(selection_dir, "selection")
    if (
        selection["fit_sha256"] != fit_hash
        or selection["protocol_sha256"] != fit["protocol_sha256"]
        or selection["source_tree"] != fit["source_tree"]
        or selection["runtime"] != fit["runtime"]
        or selection["selected_candidate"] not in CANDIDATES
        or selection["candidate_order"] != list(CANDIDATES)
        or selection["selected_candidate"]
        != min(CANDIDATES, key=lambda name: selection["metrics"][name]["log_loss"])
    ):
        raise ValueError("selection/fit/protocol seal mismatch")
    _verify_inputs(selection["data_inputs"])
    claim = {
        "selection_sha256": selection_hash,
        "fit_sha256": fit_hash,
        "protocol_sha256": fit["protocol_sha256"],
        "selected_candidate": selection["selected_candidate"],
    }
    write_json(selection_dir / "confirmation-claim.json", claim)
    output.mkdir(parents=True)
    try:
        path = get_data()
        input_seals = _seal_inputs((path, path.parent / "provenance.json"))
        records, input_hash = _acquired_role(
            path, manifests["confirmation"], protocol, "confirmation"
        )
        report = evaluate_temporal(records, _predictions(base, maps, records), baseline="raw")
        selected = selection["selected_candidate"]
        report["primary_comparison"] = report["comparisons"].get(
            selected,
            {
                "candidate": "raw",
                "reference": "raw",
                "status": "raw_selected; identical predictions, not equivalence evidence",
                "mean_log_loss_difference": 0.0,
                "count": report["support"]["count"],
                "cluster_count": report["support"]["shard_count"],
                "ci95": None,
            },
        )
        report["provenance"] = {
            **claim,
            "confirmation_input_sha256": input_hash,
            "source_tree": fit["source_tree"],
            "fit_settings": fit["fit_settings"],
            "candidate_bundle_ids": {
                name: entry["bundle_id"] for name, entry in fit["candidates"].items()
            },
        }
        _verify_fit(protocol_path, fitted_dir, load_assets=False)
        _verify_inputs(selection["data_inputs"])
        _verify_inputs(input_seals)
        if file_sha256(selection_dir / "selection.json") != selection_hash:
            raise ValueError("selection changed during confirmation")
        write_json(output / "report.json", report)
        write_json(
            output / "complete.json",
            {"report_sha256": file_sha256(output / "report.json"), **claim},
        )
        return report
    except BaseException as error:
        _failure(output, error)
        raise
