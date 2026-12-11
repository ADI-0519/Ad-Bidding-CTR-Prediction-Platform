"""Sealed frozen-ensemble prefixes, expanded LR selection and fresh confirmation."""

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

import numpy as np
from scipy.sparse import vstack

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.calibration import FIT_SETTINGS, CalibrationMap, fit_calibrator
from ctr_platform.calibration_study import (
    _acquired_role,
    _checked_metadata,
    _data_reader,
    _failure,
    _historical,
    _metadata_bytes,
    _publish,
    _runtime_seal,
    _seal_inputs,
    _stage,
    _verify_inputs,
)
from ctr_platform.data import validate_development_splits
from ctr_platform.evaluation import BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, evaluate_temporal
from ctr_platform.experiment import _source_snapshot
from ctr_platform.ml_experiment import _api_parity, _load_role, _prepared
from ctr_platform.model import (
    ARTIFACT_FILES,
    export_prefix_bundle,
    load_bundle,
    verify_prefix_derivation,
)
from ctr_platform.sampling import _integer, _json, _manifest
from ctr_platform.training import LR_FIT_SETTINGS, _CpuBudget, fit_logistic_baseline

ROUNDS = (25, 100, 200, 400)
METHODS = ("raw", "sigmoid")
BUNDLES = tuple(f"prefix{rounds:03d}_{method}" for rounds in ROUNDS for method in METHODS)
CANDIDATES = (*BUNDLES, "logistic_regression")
DEVELOPMENT_ROLES = ("fit", "tune", "calibrate")
DEVELOPMENT_LABELS = {
    "fit": ["2015-02-15", "2015-02-16", "2015-02-17"],
    "tune": ["2015-02-18"],
    "calibrate": ["2015-02-19"],
}
LR_CS = (0.001, 0.01, 0.1, 1.0, 10.0)


def _protocol(path):
    raw = _metadata_bytes(path)
    protocol = _json(raw)
    if type(protocol.get("protocol_version")) is not int or protocol["protocol_version"] != 1:
        raise ValueError("unsupported frontier protocol")
    if (
        protocol.get("prefix_rounds") != list(ROUNDS)
        or protocol.get("methods") != list(METHODS)
        or protocol.get("candidate_order") != list(CANDIDATES)
    ):
        raise ValueError("frontier prefix/method/candidate family differs from the fixed protocol")
    if (
        protocol.get("lr_cs") != list(LR_CS)
        or protocol.get("lr_fit_settings") != dict(LR_FIT_SETTINGS)
        or protocol.get("fit_settings") != dict(FIT_SETTINGS)
    ):
        raise ValueError("frontier baseline/calibration settings differ from implementation")
    if (
        protocol.get("primary_candidate") != "prefix100_sigmoid"
        or protocol.get("primary_baseline") != "prefix400_sigmoid"
    ):
        raise ValueError("frontier primary contrast differs from the predeclared comparison")
    if protocol.get("development_roles", DEVELOPMENT_LABELS) != DEVELOPMENT_LABELS:
        raise ValueError("only the old development-only roles may be read")
    if protocol.get("fit_attempts", {"logistic_regression": 5, "sigmoid": 4, "xgboost": 0}) != {
        "logistic_regression": 5,
        "sigmoid": 4,
        "xgboost": 0,
    }:
        raise ValueError("frontier fit-attempt budget changed")
    _integer(protocol.get("seed"), "frontier seed", 0)
    if _integer(protocol.get("cpu_budget_seconds"), "frontier CPU budget") > 1800:
        raise ValueError("frontier cumulative CPU budget exceeds 1800 seconds")
    bootstrap = protocol.get("bootstrap", {})
    if (
        bootstrap.get("resamples", BOOTSTRAP_RESAMPLES) != BOOTSTRAP_RESAMPLES
        or bootstrap.get("seed", BOOTSTRAP_SEED) != BOOTSTRAP_SEED
    ):
        raise ValueError("frontier bootstrap settings differ from shared evaluation")
    budget = _integer(protocol.get("max_source_bytes"), "frontier source budget")
    if budget > 1_000_000_000:
        raise ValueError("frontier source budget exceeds 1 GB")
    meta = protocol["role_manifests"]["confirmation"]
    manifest, digest, _ = _manifest(path.parent / meta["path"], budget)
    if digest != meta["sha256"] or any(
        manifest[key] != protocol[key] for key in ("source", "revision", "seed")
    ):
        raise ValueError("frontier confirmation manifest checksum/source mismatch")
    if protocol.get("sampling_manifest", manifest) != manifest:
        raise ValueError("frontier confirmation subview differs from the full manifest")
    labels = [entry["day"] for entry in manifest["selection"]]
    if (
        len(labels) != 3
        or any(label < "2015-02-28" for label in labels)
        or sum(len(entry["shards"]) for entry in manifest["selection"]) != 6
    ):
        raise ValueError("frontier confirmation requires six previously unused later shards")
    if protocol.get("roles", {"confirmation": labels}) != {"confirmation": labels}:
        raise ValueError("frontier confirmation labels differ from their declared role")
    return protocol, manifest, sha256(raw).hexdigest()


def _development(prepared_dir, parent_path, protocol):
    prepared, prepared_hash = _prepared(prepared_dir)
    if prepared_hash != protocol["prepared_manifest_sha256"] or any(
        prepared["protocol"]["splits"][role] != DEVELOPMENT_LABELS[role]
        for role in DEVELOPMENT_ROLES
    ):
        raise ValueError("old prepared development-role checksum/membership mismatch")
    cal = prepared["roles"]["calibrate"]
    historical = {
        "day": "2015-02-19",
        "count": cal["count"],
        "sha256": cal["sha256"],
        "prepared_manifest_sha256": prepared_hash,
        "allowed_shards": [
            shard["path"]
            for day in prepared["protocol"]["selection"]
            if day["day"] == "2015-02-19"
            for shard in day["shards"]
        ],
    }
    parent, calibration = _historical(
        prepared_dir / cal["file"], {**protocol, "historical": historical}, parent_path
    )
    if parent.booster.num_boosted_rounds() != 400:
        raise ValueError("frontier requires the exact 400-round parent")
    records = {role: _load_role(prepared_dir, prepared, role) for role in ("fit", "tune")}
    records["calibrate"] = calibration
    validate_development_splits(records)
    return prepared, parent, records


def _encoded(bundle, records):
    return vstack(
        [
            bundle.encoder.transform([r.features for r in records[start : start + 8192]])
            for start in range(0, len(records), 8192)
        ],
        format="csr",
    )


def _inventory(directory):
    expected = {
        f"bundles/{name}/{filename}"
        for name in BUNDLES
        for filename in (*ARTIFACT_FILES, "manifest.json")
    }
    expected |= {f"trials/lr-{index:02d}.json" for index in range(5)}
    expected |= {
        f"trials/sigmoid-{rounds:03d}{suffix}.json"
        for rounds in ROUNDS
        for suffix in ("", "-started")
    }
    expected.add("lr-selection.json")
    actual = {
        p.relative_to(directory).as_posix()
        for folder in (directory / "bundles", directory / "trials")
        for p in folder.rglob("*")
        if p.is_file()
    }
    if (directory / "lr-selection.json").is_file():
        actual.add("lr-selection.json")
    if actual != expected:
        raise ValueError("frontier artifact/trial inventory mismatch")
    seals = {}
    for relative in sorted(expected):
        path = directory / relative
        if not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError("frontier artifact escapes its generation")
        seals[relative] = {"bytes": path.stat().st_size, "sha256": file_sha256(path)}
    for name in BUNDLES:
        prefix = f"bundles/{name}/"
        manifest = _checked_metadata(
            directory / prefix / "manifest.json", seals[prefix + "manifest.json"]["sha256"]
        )
        if set(manifest.get("files", {})) != set(ARTIFACT_FILES) or any(
            seals[prefix + f]["sha256"] != digest for f, digest in manifest["files"].items()
        ):
            raise ValueError("frontier bundle artifact manifest checksum mismatch")
    return seals


def _linear_fingerprint(coefficients, intercept):
    return sha256(
        np.asarray(coefficients, dtype="<f8").tobytes()
        + canonical_json({"intercept": float(intercept)})
    ).hexdigest()


def _verify_lr_selection(selection):
    trials = selection["trials"]
    if (
        selection["C_order"] != list(LR_CS)
        or selection["settings"] != dict(LR_FIT_SETTINGS)
        or len(trials) != 5
        or [trial["parameters"]["C"] for trial in trials] != list(LR_CS)
        or any(trial["status"] != "completed" for trial in trials)
        or selection["selected_C"]
        != min(trials, key=lambda row: row["tune_log_loss"])["parameters"]["C"]
    ):
        raise ValueError("frontier LR trial order/selection differs from the frozen rule")


def _assets(directory, candidates, parent_path, protocol, selection, lr_hash, *, load_assets=True):
    parent_manifest = _checked_metadata(
        parent_path / "manifest.json", protocol["base_bundle_manifest_sha256"]
    )
    parent_id = sha256(canonical_json(parent_manifest)).hexdigest()
    maps, models = {}, {}
    shared_linear, shared_encoder = set(), set()
    for name in BUNDLES:
        entry = candidates[name]
        if entry["path"] != f"bundles/{name}" or entry["predictor"] != "xgboost":
            raise ValueError("frontier candidate path/predictor differs")
        path = directory / entry["path"]
        manifest = _checked_metadata(path / "manifest.json", entry["manifest_sha256"])
        if sha256(canonical_json(manifest)).hexdigest() != entry["bundle_id"]:
            raise ValueError("frontier candidate bundle identity changed")
        mapping = CalibrationMap.from_dict(
            _checked_metadata(path / "calibrator.json", manifest["files"]["calibrator.json"])
        )
        expected_rounds = int(name[6:9])
        expected_method = name.split("_", 1)[1]
        metadata = _checked_metadata(path / "report.json", manifest["files"]["report.json"])
        if (
            mapping.method != expected_method
            or metadata["prefix_rounds"] != expected_rounds
            or metadata["lr_selection_sha256"] != lr_hash
            or metadata.get("derivation") != "frozen_booster_prefix"
            or metadata.get("parent_bundle_id") != parent_id
            or metadata.get("parent_manifest_sha256") != protocol["base_bundle_manifest_sha256"]
            or metadata.get("parent_tree_sha256") != parent_manifest["files"]["xgboost.ubj"]
            or metadata.get("linear_artifact_sha256") != manifest["files"]["linear.npz"]
        ):
            raise ValueError("frontier method/prefix/linear-selection semantic identity differs")
        shared_linear.add(manifest["files"]["linear.npz"])
        shared_encoder.add(manifest["files"]["encoder.json"])
        if expected_method == "sigmoid":
            raw = candidates[f"prefix{expected_rounds:03d}_raw"]
            raw_manifest = _checked_metadata(
                directory / raw["path"] / "manifest.json", raw["manifest_sha256"]
            )
            if manifest["files"]["xgboost.ubj"] != raw_manifest["files"]["xgboost.ubj"]:
                raise ValueError("raw/sigmoid variants have different native prefix bytes")
            maps[expected_rounds] = mapping
        elif load_assets:
            proof = verify_prefix_derivation(parent_path, path)
            if proof["prefix_rounds"] != expected_rounds or proof["method"] != "raw":
                raise ValueError("actual native prefix differs from candidate identity")
            models[expected_rounds] = load_bundle(path)
    alias = candidates["logistic_regression"]
    reference = candidates["prefix400_raw"]
    if (
        alias != {**reference, "predictor": "logistic_regression"}
        or len(shared_linear) != 1
        or len(shared_encoder) != 1
    ):
        raise ValueError("frontier shared LR/encoder identity or explicit alias differs")
    if (
        load_assets
        and _linear_fingerprint(models[400].coefficients, models[400].intercept)
        != selection["numeric_parameters_sha256"]
    ):
        raise ValueError("exported LR coefficients differ from the selected baseline")
    return models, maps


def _verify_fit(protocol_path, directory, *, load_assets=True):
    protocol, confirmation, protocol_hash = _protocol(protocol_path)
    report, fit_hash = _stage(directory, "fit")
    if (
        report["protocol_sha256"] != protocol_hash
        or report["source_tree"] != _source_snapshot()
        or report["runtime"] != _runtime_seal()
    ):
        raise ValueError("frontier protocol/source/runtime seal changed")
    _verify_inputs(report["data_inputs"])
    if _inventory(directory) != report["files"]:
        raise ValueError("frontier artifact checksum/seal changed")
    selection = _checked_metadata(
        directory / "lr-selection.json", report["files"]["lr-selection.json"]["sha256"]
    )
    if selection["selected_C"] != report["selected_C"] or len(selection["trials"]) != 5:
        raise ValueError("frontier LR-selection seal differs")
    _verify_lr_selection(selection)
    models, maps = _assets(
        directory,
        report["candidates"],
        Path(report["base_bundle_path"]),
        protocol,
        selection,
        report["files"]["lr-selection.json"]["sha256"],
        load_assets=load_assets,
    )
    return protocol, confirmation, report, fit_hash, models, maps


def fit_frontier(
    protocol_path: Path, prepared_dir: Path, base_bundle_path: Path, output: Path
) -> dict:
    protocol_path, prepared_dir, base_bundle_path, output = map(
        Path, (protocol_path, prepared_dir, base_bundle_path, output)
    )
    if output.exists():
        raise FileExistsError("frontier fit generation already exists")
    protocol, _confirmation, protocol_hash = _protocol(protocol_path)
    source, runtime = _source_snapshot(), _runtime_seal()
    output.mkdir(parents=True)
    budget = _CpuBudget(protocol["cpu_budget_seconds"])
    try:
        prepared, prepared_hash = _prepared(prepared_dir)
        data_paths = [
            prepared_dir / "prepared.json",
            prepared_dir / "protocol.json",
            *(prepared_dir / prepared["roles"][role]["file"] for role in DEVELOPMENT_ROLES),
            *(base_bundle_path / name for name in (*ARTIFACT_FILES, "manifest.json")),
            base_bundle_path.parent / "selection.json",
            base_bundle_path.parent / "selection-complete.json",
        ]
        data_seals = _seal_inputs(data_paths)
        prepared, parent, records = _development(prepared_dir, base_bundle_path, protocol)
        counts = {role: len(rows) for role, rows in records.items()}
        labels = {
            role: np.asarray([record.label for record in rows], dtype=np.int32)
            for role, rows in records.items()
        }
        fit_matrix, tune_matrix = (_encoded(parent, records[role]) for role in ("fit", "tune"))
        calibration = records["calibrate"]
        del records
        budget.check()
        lr_events = []

        def progress(event):
            index = len(lr_events)
            if index >= 5:
                raise ValueError("LR fitter exceeded the five-trial protocol")
            write_json(output / "trials" / f"lr-{index:02d}.json", event)
            lr_events.append(event)

        coefficients, intercept, selected_c, lr_trials = fit_logistic_baseline(
            fit_matrix,
            labels["fit"],
            tune_matrix,
            labels["tune"],
            cs=LR_CS,
            seed=protocol["seed"],
            cpu_budget_seconds=budget.seconds - budget.elapsed(),
            progress_callback=progress,
        )
        budget.check()
        if len(lr_trials) != 5 or lr_trials != lr_events or selected_c not in LR_CS:
            raise ValueError("LR fitter returned incomplete trial/selection accounting")
        lr_selection = {
            "selected_C": selected_c,
            "C_order": list(LR_CS),
            "settings": dict(LR_FIT_SETTINGS),
            "trials": lr_trials,
            "coefficient_count": len(coefficients),
            "numeric_parameters_sha256": _linear_fingerprint(coefficients, intercept),
        }
        _verify_lr_selection(lr_selection)
        write_json(output / "lr-selection.json", lr_selection)
        lr_hash = file_sha256(output / "lr-selection.json")
        del fit_matrix, tune_matrix
        cal_matrix = _encoded(parent, calibration)
        candidates, calibration_trials = {}, []
        for rounds in ROUNDS:
            budget.check()
            raw_name = f"prefix{rounds:03d}_raw"
            raw_path = output / "bundles" / raw_name
            common = {"lr_selection_sha256": lr_hash, "study": "fixed-parent model frontier"}
            export_prefix_bundle(
                base_bundle_path,
                rounds,
                CalibrationMap("raw"),
                coefficients,
                intercept,
                raw_path,
                common,
            )
            raw = load_bundle(raw_path)
            margins = raw.predict_margins_encoded(cal_matrix)
            trial_path = output / "trials" / f"sigmoid-{rounds:03d}"
            write_json(
                Path(str(trial_path) + "-started.json"),
                {"prefix_rounds": rounds, "method": "sigmoid"},
            )
            try:
                mapping = fit_calibrator("sigmoid", margins, labels["calibrate"])
                if mapping.method != "sigmoid":
                    raise ValueError("sigmoid fitter returned a different method")
            except BaseException as error:
                write_json(
                    Path(str(trial_path) + "-failed.json"),
                    {
                        "prefix_rounds": rounds,
                        "error_type": type(error).__name__,
                        "error": str(error)[:4096],
                    },
                )
                raise
            budget.check()
            trial = {
                "prefix_rounds": rounds,
                "method": "sigmoid",
                "count": len(calibration),
                "parameters": mapping.to_dict(),
                "cumulative_process_cpu_seconds": budget.elapsed(),
            }
            write_json(Path(str(trial_path) + ".json"), trial)
            calibration_trials.append(trial)
            sigmoid_name = f"prefix{rounds:03d}_sigmoid"
            sigmoid_path = output / "bundles" / sigmoid_name
            export_prefix_bundle(
                base_bundle_path, rounds, mapping, coefficients, intercept, sigmoid_path, common
            )
            for name, path in ((raw_name, raw_path), (sigmoid_name, sigmoid_path)):
                bundle = load_bundle(path)
                proof = verify_prefix_derivation(base_bundle_path, path)
                if proof["prefix_rounds"] != rounds or proof["method"] != name.split("_", 1)[1]:
                    raise ValueError("prefix export semantic proof failed")
                _api_parity(path, bundle, calibration[:8])
                candidates[name] = {
                    "path": path.relative_to(output).as_posix(),
                    "bundle_id": bundle.bundle_id,
                    "manifest_sha256": file_sha256(path / "manifest.json"),
                    "predictor": "xgboost",
                }
        candidates["logistic_regression"] = {
            **candidates["prefix400_raw"],
            "predictor": "logistic_regression",
        }
        budget.check()
        _verify_inputs(data_seals)
        if (
            source != _source_snapshot()
            or runtime != _runtime_seal()
            or file_sha256(protocol_path) != protocol_hash
        ):
            raise ValueError("frontier protocol/source/runtime changed during development")
        report = {
            "format_version": 1,
            "protocol_sha256": protocol_hash,
            "source_tree": source,
            "runtime": runtime,
            "prepared_sha256": prepared_hash,
            "base_bundle_path": str(base_bundle_path.resolve()),
            "base_bundle_id": parent.bundle_id,
            "development_counts": counts,
            "lr_trials": lr_trials,
            "selected_C": selected_c,
            "calibration_trials": calibration_trials,
            "candidate_order": list(CANDIDATES),
            "candidates": candidates,
            "data_inputs": data_seals,
            "files": _inventory(output),
            "process_cpu_seconds": budget.elapsed(),
            "xgboost_training_calls": 0,
            "confirmation_records_read": False,
        }
        _assets(
            output,
            candidates,
            base_bundle_path,
            protocol,
            _checked_metadata(output / "lr-selection.json", lr_hash),
            lr_hash,
        )
        budget.check()
        _verify_inputs(data_seals)
        if (
            source != _source_snapshot()
            or runtime != _runtime_seal()
            or file_sha256(protocol_path) != protocol_hash
        ):
            raise ValueError("frontier protocol/source/runtime changed before fit seal")
        report["process_cpu_seconds"] = budget.elapsed()
        _publish(output, "fit", report)
        return report
    except BaseException as error:
        _failure(output, error)
        raise


def _predictions(models, maps, records, *, case_prefix="prefix"):
    if case_prefix not in ("prefix", "budget"):
        raise ValueError("unsupported estimator family prefix")
    names = [f"{case_prefix}{n:03d}_{method}" for n in ROUNDS for method in METHODS]
    predictions = {
        name: np.empty(len(records), dtype=np.float64) for name in (*names, "logistic_regression")
    }
    raw = CalibrationMap("raw")
    encoder = models[400].encoder
    for start in range(0, len(records), 8192):
        rows = records[start : start + 8192]
        matrix = encoder.transform([r.features for r in rows])
        for rounds in ROUNDS:
            margins = models[rounds].predict_margins_encoded(matrix)
            predictions[f"{case_prefix}{rounds:03d}_raw"][start : start + len(rows)] = raw.predict(
                margins
            )
            predictions[f"{case_prefix}{rounds:03d}_sigmoid"][start : start + len(rows)] = maps[
                rounds
            ].predict(margins)
        predictions["logistic_regression"][start : start + len(rows)] = models[400].predict_encoded(
            matrix, predictor="logistic_regression"
        )
    return predictions


def confirm_frontier(
    protocol_path: Path,
    data_path: Path | None,
    fitted_dir: Path,
    output: Path,
    *,
    acquire_data: Callable[[], Path] | None = None,
) -> dict:
    protocol_path, fitted_dir, output = map(Path, (protocol_path, fitted_dir, output))
    if output.exists():
        raise FileExistsError("frontier confirmation generation already exists")
    reader = _data_reader(data_path, acquire_data)
    protocol, manifest, fit, fit_hash, models, maps = _verify_fit(protocol_path, fitted_dir)
    claim = {
        "fit_sha256": fit_hash,
        "protocol_sha256": fit["protocol_sha256"],
        "primary_candidate": protocol["primary_candidate"],
        "primary_baseline": protocol["primary_baseline"],
    }
    write_json(fitted_dir / "confirmation-claim.json", claim)
    output.mkdir(parents=True)
    try:
        path = reader()
        inputs = _seal_inputs((path, path.parent / "provenance.json"))
        adapter = {
            "role_manifest_sha256": {
                "confirmation": protocol["role_manifests"]["confirmation"]["sha256"]
            }
        }
        records, input_hash = _acquired_role(path, manifest, adapter, "confirmation")
        report = evaluate_temporal(
            records, _predictions(models, maps, records), baseline=protocol["primary_baseline"]
        )
        report["primary_comparison"] = report["comparisons"][protocol["primary_candidate"]]
        report["provenance"] = {
            **claim,
            "confirmation_input_sha256": input_hash,
            "source_tree": fit["source_tree"],
            "candidate_bundle_ids": {
                name: entry["bundle_id"] for name, entry in fit["candidates"].items()
            },
            "selected_C": fit["selected_C"],
            "calibration_fit_settings": dict(FIT_SETTINGS),
            "lr_fit_settings": dict(LR_FIT_SETTINGS),
        }
        _verify_fit(protocol_path, fitted_dir, load_assets=False)
        _verify_inputs(inputs)
        if _stage(fitted_dir, "fit")[1] != fit_hash:
            raise ValueError("frontier fit seal changed during confirmation")
        write_json(output / "report.json", report)
        write_json(
            output / "complete.json",
            {"report_sha256": file_sha256(output / "report.json"), **claim},
        )
        return report
    except BaseException as error:
        _failure(output, error)
        raise
