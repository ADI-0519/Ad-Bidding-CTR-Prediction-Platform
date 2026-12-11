"""Budget-specific tune selection using shared native trajectories and sealed stages."""

import json
import math
import re
from hashlib import sha256
from pathlib import Path

import numpy as np

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.calibration import FIT_SETTINGS, CalibrationMap, fit_calibrator
from ctr_platform.calibration_study import (
    _acquired_role,
    _checked_metadata,
    _data_reader,
    _failure,
    _metadata_bytes,
    _publish,
    _runtime_seal,
    _seal_inputs,
    _stage,
    _verify_inputs,
)
from ctr_platform.evaluation import BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, evaluate_temporal
from ctr_platform.experiment import _source_snapshot
from ctr_platform.ml_experiment import _api_parity, _prepared
from ctr_platform.model import (
    ARTIFACT_FILES,
    export_budget_bundle,
    load_bundle,
    verify_budget_derivation,
)
from ctr_platform.model_frontier import (
    DEVELOPMENT_LABELS,
    DEVELOPMENT_ROLES,
    _development,
    _encoded,
    _linear_fingerprint,
    _predictions,
    _verify_lr_selection,
)
from ctr_platform.sampling import _integer, _json, _manifest
from ctr_platform.training import TrainingConfig, _base_parameters, _CpuBudget, fit_budget_boosters

ROUNDS = (25, 100, 200, 400)
GRID = tuple(
    {"max_depth": d, "eta": e, "min_child_weight": 5}
    for d in (2, 4, 6)
    for e in (0.05, 0.1, 0.2, 0.3)
)
BUNDLES = tuple(f"budget{n:03d}_{m}" for n in ROUNDS for m in ("raw", "sigmoid"))
CANDIDATES = (*BUNDLES, "logistic_regression")
FINAL_LABELS = ["2015-03-03", "2015-03-04", "2015-03-05"]


def _protocol(path):
    raw = _metadata_bytes(path)
    protocol = _json(raw)
    if (
        type(protocol.get("protocol_version")) is not int
        or protocol["protocol_version"] != 1
        or protocol.get("round_budgets") != list(ROUNDS)
        or protocol.get("candidate_order") != list(CANDIDATES)
        or protocol.get("xgboost_grid") != list(GRID)
        or protocol.get("training_seed") != 20261206
        or protocol.get("fit_settings") != dict(FIT_SETTINGS)
        or protocol.get("development_roles") != DEVELOPMENT_LABELS
        or protocol.get("primary_candidate") != "budget100_sigmoid"
        or protocol.get("primary_baseline") != "budget400_sigmoid"
        or protocol.get("fit_attempts") != {"xgboost": 12, "sigmoid": 4, "logistic_regression": 0}
        or protocol.get("early_stopping") is not False
    ):
        raise ValueError("budget protocol differs from the declared fixed selection design")
    if _integer(protocol.get("cpu_budget_seconds"), "budget CPU allowance") > 1800:
        raise ValueError("budget study CPU allowance exceeds 1800 seconds")
    if protocol.get("bootstrap") != {"resamples": BOOTSTRAP_RESAMPLES, "seed": BOOTSTRAP_SEED}:
        raise ValueError("budget bootstrap differs from shared evaluation")
    maximum = _integer(protocol.get("max_source_bytes"), "budget source allowance")
    if maximum > 1_000_000_000:
        raise ValueError("budget source allowance exceeds 1 GB")
    meta = protocol["role_manifests"]["confirmation"]
    manifest, digest, _ = _manifest(path.parent / meta["path"], maximum)
    if (
        digest != meta["sha256"]
        or any(manifest[k] != protocol[k] for k in ("source", "revision", "seed"))
        or [day["day"] for day in manifest["selection"]] != FINAL_LABELS
        or sum(len(day["shards"]) for day in manifest["selection"]) != 6
        or any(len(day["shards"]) != 2 for day in manifest["selection"])
        or manifest["intended_rows"] > 300_000
        or any(
            shard["rows_to_select"] > 50_000
            for day in manifest["selection"]
            for shard in day["shards"]
        )
        or protocol.get("sampling_manifest") != manifest
    ):
        raise ValueError("budget fresh confirmation manifest/identity differs")
    if set(protocol["linear_reference"]) != {
        "bundle_manifest_sha256",
        "fit_sha256",
        "selection_sha256",
        "numeric_parameters_sha256",
    }:
        raise ValueError("budget linear reference anchors differ")
    for value in protocol["linear_reference"].values():
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ValueError("linear reference must contain immutable SHA256 anchors")
    return protocol, manifest, sha256(raw).hexdigest()


def _linear_reference(path, protocol):
    """Reuse old selected coefficients, not old source/runtime as new execution proof."""
    path = Path(path)
    fit_dir = path.parent.parent
    fit, digest = _stage(fit_dir, "fit")
    anchors = protocol["linear_reference"]
    meta = fit["candidates"]["prefix400_raw"]
    if (
        digest != anchors["fit_sha256"]
        or path.resolve() != (fit_dir / meta["path"]).resolve()
        or meta["manifest_sha256"] != anchors["bundle_manifest_sha256"]
    ):
        raise ValueError("frozen linear fit/path identity differs")
    manifest = _checked_metadata(path / "manifest.json", anchors["bundle_manifest_sha256"])
    if sha256(canonical_json(manifest)).hexdigest() != meta["bundle_id"]:
        raise ValueError("frozen linear bundle identity differs")
    selection = _checked_metadata(fit_dir / "lr-selection.json", anchors["selection_sha256"])
    _verify_lr_selection(selection)
    bundle = load_bundle(path)
    if (
        bundle.bundle_id != meta["bundle_id"]
        or selection["numeric_parameters_sha256"] != anchors["numeric_parameters_sha256"]
        or _linear_fingerprint(bundle.coefficients, bundle.intercept)
        != anchors["numeric_parameters_sha256"]
        or fit["files"]["lr-selection.json"]["sha256"] != anchors["selection_sha256"]
    ):
        raise ValueError("frozen linear coefficients differ from their selection")
    return bundle, selection


def _inventory(directory):
    expected = {
        f"bundles/{name}/{file}" for name in BUNDLES for file in (*ARTIFACT_FILES, "manifest.json")
    }
    expected |= {f"trajectories/xgboost-{i:04d}.ubj" for i in range(12)}
    expected |= {f"trials/xgboost-{i:04d}.json" for i in range(12)}
    expected |= {f"trials/sigmoid-{n:03d}.json" for n in ROUNDS}
    expected.add("linear-reference.json")
    actual = {
        p.relative_to(directory).as_posix()
        for name in ("bundles", "trajectories", "trials")
        for p in (directory / name).rglob("*")
        if p.is_file()
    }
    if (directory / "linear-reference.json").is_file():
        actual.add("linear-reference.json")
    if actual != expected:
        raise ValueError("budget artifact/trial inventory differs")
    seals = {}
    for name in sorted(expected):
        path = directory / name
        if not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError("budget artifact escapes its generation")
        seals[name] = {"sha256": file_sha256(path), "bytes": path.stat().st_size}
    return seals


def _selections(directory, protocol):
    trials = []
    for index, overrides in enumerate(GRID):
        trial = _json(_metadata_bytes(directory / "trials" / f"xgboost-{index:04d}.json"))
        expected = {
            **_base_parameters(TrainingConfig(max_rounds=400, seed=protocol["training_seed"])),
            **overrides,
        }
        losses = trial.get("budget_tune_log_loss", {})
        if (
            trial.get("status") != "completed"
            or trial.get("family") != "xgboost"
            or trial.get("trial_id") != f"xgboost-{index:04d}"
            or trial.get("parameters") != expected
            or trial.get("boosting_rounds") != 400
            or trial.get("training_scope")
            != "fresh_fixed_parameter_trajectory_shared_across_budgets"
            or set(losses) != {str(n) for n in ROUNDS}
            or any(
                type(v) not in (int, float) or not math.isfinite(v) or v < 0
                for v in losses.values()
            )
            or trial.get("tune_log_loss") != losses.get("400")
        ):
            raise ValueError("budget training receipt or per-budget validation scores differ")
        trials.append(trial)
    winners = {
        str(n): min(range(12), key=lambda i: trials[i]["budget_tune_log_loss"][str(n)])
        for n in ROUNDS
    }
    return trials, winners


def _complexity(booster):
    roots = [json.loads(tree) for tree in booster.get_dump(dump_format="json")]
    stack, nodes, leaves = list(roots), 0, 0
    while stack:
        node = stack.pop()
        nodes += 1
        if "leaf" in node:
            leaves += 1
        else:
            stack.extend(node["children"])
    return {"trees": len(roots), "nodes": nodes, "leaves": leaves}


def _assets(directory, fit, protocol, *, load_assets):
    models, maps, linear_hashes, encoder_hashes = {}, {}, set(), set()
    reference_path = Path(fit["base_bundle_path"])
    linear, _selection = _linear_reference(Path(fit["linear_bundle_path"]), protocol)
    if _checked_metadata(
        directory / "linear-reference.json", fit["files"]["linear-reference.json"]["sha256"]
    ) != {
        **protocol["linear_reference"],
        "selected_C": _selection["selected_C"],
        "new_linear_fits": 0,
    }:
        raise ValueError("budget linear-reference receipt differs")
    for name in BUNDLES:
        rounds = int(name[6:9])
        method = name.split("_", 1)[1]
        index = fit["selected_indices"][str(rounds)]
        entry = fit["candidates"][name]
        if entry["path"] != f"bundles/{name}" or entry["predictor"] != "xgboost":
            raise ValueError("budget candidate path/predictor differs")
        path = directory / entry["path"]
        manifest = _checked_metadata(path / "manifest.json", entry["manifest_sha256"])
        proof = verify_budget_derivation(
            reference_path,
            path,
            directory / "trajectories" / f"xgboost-{index:04d}.ubj",
            fit["files"][f"trials/xgboost-{index:04d}.json"]["sha256"],
        )
        if (
            proof["bundle_id"] != entry["bundle_id"]
            or proof["round_budget"] != rounds
            or proof["method"] != method
            or proof["training_trial_id"] != f"xgboost-{index:04d}"
            or proof["lr_selection_sha256"] != protocol["linear_reference"]["selection_sha256"]
            or proof["trajectory_rounds"] != 400
        ):
            raise ValueError("budget method/round/selected-training identity differs")
        bundle = load_bundle(path)
        if (
            _linear_fingerprint(bundle.coefficients, bundle.intercept)
            != protocol["linear_reference"]["numeric_parameters_sha256"]
        ):
            raise ValueError("budget model changed the frozen linear coefficients")
        linear_hashes.add(manifest["files"]["linear.npz"])
        encoder_hashes.add(manifest["files"]["encoder.json"])
        if method == "sigmoid":
            receipt = _checked_metadata(
                directory / "trials" / f"sigmoid-{rounds:03d}.json",
                fit["files"][f"trials/sigmoid-{rounds:03d}.json"]["sha256"],
            )
            if receipt != {
                "round_budget": rounds,
                "count": fit["development_counts"]["calibrate"],
                "map": bundle.calibrator.to_dict(),
            }:
                raise ValueError("deployed calibration differs from its fixed-fit receipt")
            maps[rounds] = bundle.calibrator
        else:
            if fit["complexity"][str(rounds)] != {
                **_complexity(bundle.booster),
                "rounds": rounds,
                "native_bytes": (path / "xgboost.ubj").stat().st_size,
            }:
                raise ValueError("budget complexity summary differs from the stored model")
            if load_assets:
                models[rounds] = bundle
    raw = fit["candidates"]["budget400_raw"]
    if fit["candidates"]["logistic_regression"] != {**raw, "predictor": "logistic_regression"}:
        raise ValueError("budget LR alias differs from the full-budget raw identity")
    if len(linear_hashes) != 1 or encoder_hashes != {
        file_sha256(Path(fit["linear_bundle_path"]) / "encoder.json")
    }:
        raise ValueError("budget models do not share the frozen encoder/linear artifact")
    return models, maps


def _verify_fit(protocol_path, directory, *, load_assets=True):
    protocol_path, directory = Path(protocol_path), Path(directory)
    protocol, manifest, protocol_hash = _protocol(protocol_path)
    fit, digest = _stage(directory, "fit")
    if (
        fit["protocol_sha256"] != protocol_hash
        or fit["source_tree"] != _source_snapshot()
        or fit["runtime"] != _runtime_seal()
    ):
        raise ValueError("budget fit protocol/source/runtime seal changed")
    _verify_inputs(fit["data_inputs"])
    if _inventory(directory) != fit["files"]:
        raise ValueError("budget artifact seals changed")
    trials, winners = _selections(directory, protocol)
    if (
        fit["trials"] != trials
        or fit["selected_indices"] != winners
        or fit["candidate_order"] != list(CANDIDATES)
        or set(fit["candidates"]) != set(CANDIDATES)
        or fit.get("training_calls") != 12
        or fit.get("validation_candidates") != 48
        or fit.get("linear_training_calls") != 0
        or fit.get("confirmation_records_read") is not False
    ):
        raise ValueError("budget selections differ from the completed tune grid")
    models, maps = _assets(directory, fit, protocol, load_assets=load_assets)
    _verify_inputs(fit["data_inputs"])
    if (
        _inventory(directory) != fit["files"]
        or _stage(directory, "fit")[1] != digest
        or file_sha256(protocol_path) != protocol_hash
        or fit["source_tree"] != _source_snapshot()
        or fit["runtime"] != _runtime_seal()
    ):
        raise ValueError("budget fit inputs/source/seals changed during verification")
    return protocol, manifest, fit, digest, models, maps


def fit_budget_study(protocol_path, prepared_dir, base_bundle_path, linear_bundle_path, output):
    protocol_path, prepared_dir, base_bundle_path, linear_bundle_path, output = map(
        Path, (protocol_path, prepared_dir, base_bundle_path, linear_bundle_path, output)
    )
    if output.exists():
        raise FileExistsError("budget fit generation already exists")
    protocol, _manifest, protocol_hash = _protocol(protocol_path)
    source, runtime = _source_snapshot(), _runtime_seal()
    budget = _CpuBudget(protocol["cpu_budget_seconds"])
    output.mkdir(parents=True)
    try:
        prepared, _prepared_hash = _prepared(prepared_dir)
        paths = [
            prepared_dir / "prepared.json",
            prepared_dir / "protocol.json",
            *(prepared_dir / prepared["roles"][role]["file"] for role in DEVELOPMENT_ROLES),
            *(base_bundle_path / name for name in (*ARTIFACT_FILES, "manifest.json")),
            base_bundle_path.parent / "selection.json",
            base_bundle_path.parent / "selection-complete.json",
            *(linear_bundle_path / name for name in (*ARTIFACT_FILES, "manifest.json")),
            linear_bundle_path.parent.parent / "fit.json",
            linear_bundle_path.parent.parent / "fit-complete.json",
            linear_bundle_path.parent.parent / "lr-selection.json",
        ]
        seals = _seal_inputs(paths)
        prepared, parent, records = _development(prepared_dir, base_bundle_path, protocol)
        linear, linear_selection = _linear_reference(linear_bundle_path, protocol)
        _verify_inputs(seals)
        if file_sha256(base_bundle_path / "encoder.json") != file_sha256(
            linear_bundle_path / "encoder.json"
        ):
            raise ValueError("tree/linear references have different encoders")
        counts = {key: len(rows) for key, rows in records.items()}
        labels = {
            key: np.asarray([r.label for r in rows], dtype=np.int32)
            for key, rows in records.items()
        }
        xfit, xtune = (_encoded(parent, records[role]) for role in ("fit", "tune"))
        calibration = records["calibrate"]
        del records
        events = []

        def progress(event):
            if event["trial_id"] != f"xgboost-{len(events):04d}" or len(events) >= 12:
                raise ValueError("budget fitter exceeded declared trial order/count")
            write_json(output / "trials" / f"{event['trial_id']}.json", event)
            events.append(event)

        budget.check()
        selected = fit_budget_boosters(
            xfit,
            labels["fit"],
            xtune,
            labels["tune"],
            TrainingConfig(
                n_features=parent.encoder.n_features, max_rounds=400, seed=protocol["training_seed"]
            ),
            xgboost_grid=GRID,
            budgets=ROUNDS,
            cpu_budget_seconds=budget.seconds - budget.elapsed(),
            progress_callback=progress,
        )
        if selected.trials != events or len(selected.trajectories) != 12:
            raise ValueError("budget fitter returned incomplete training receipts")
        _trials, winners = _selections(output, protocol)
        if {str(k): v for k, v in selected.selected_indices.items()} != winners:
            raise ValueError("budget fitter selected the wrong configuration")
        del xfit, xtune
        trajectory_dir = output / "trajectories"
        trajectory_dir.mkdir()
        for index, full in enumerate(selected.trajectories):
            if full.num_boosted_rounds() != 400 or full.num_features() != parent.encoder.n_features:
                raise ValueError("training returned an incomplete or wrong-width trajectory")
            full.save_model(trajectory_dir / f"xgboost-{index:04d}.ubj")
        write_json(
            output / "linear-reference.json",
            {
                **protocol["linear_reference"],
                "selected_C": linear_selection["selected_C"],
                "new_linear_fits": 0,
            },
        )
        xcal = _encoded(parent, calibration)
        candidates, complexity = {}, {}
        for rounds in ROUNDS:
            budget.check()
            index = winners[str(rounds)]
            full = selected.trajectories[index]
            mapping = fit_calibrator(
                "sigmoid",
                full[:rounds].inplace_predict(xcal, predict_type="margin"),
                labels["calibrate"],
            )
            write_json(
                output / "trials" / f"sigmoid-{rounds:03d}.json",
                {"round_budget": rounds, "count": len(calibration), "map": mapping.to_dict()},
            )
            for method, calibrator in (("raw", CalibrationMap("raw")), ("sigmoid", mapping)):
                name = f"budget{rounds:03d}_{method}"
                path = output / "bundles" / name
                export_budget_bundle(
                    base_bundle_path,
                    full,
                    rounds,
                    calibrator,
                    linear.coefficients,
                    linear.intercept,
                    path,
                    {
                        "training_trial_id": f"xgboost-{index:04d}",
                        "training_trial_sha256": file_sha256(
                            output / "trials" / f"xgboost-{index:04d}.json"
                        ),
                        "lr_selection_sha256": protocol["linear_reference"]["selection_sha256"],
                    },
                )
                bundle = load_bundle(path)
                _api_parity(path, bundle, calibration[:8])
                candidates[name] = {
                    "path": path.relative_to(output).as_posix(),
                    "bundle_id": bundle.bundle_id,
                    "manifest_sha256": file_sha256(path / "manifest.json"),
                    "predictor": "xgboost",
                }
                if method == "raw":
                    complexity[str(rounds)] = {
                        **_complexity(bundle.booster),
                        "rounds": rounds,
                        "native_bytes": (path / "xgboost.ubj").stat().st_size,
                    }
        candidates["logistic_regression"] = {
            **candidates["budget400_raw"],
            "predictor": "logistic_regression",
        }
        report = {
            "format_version": 1,
            "protocol_sha256": protocol_hash,
            "source_tree": source,
            "runtime": runtime,
            "base_bundle_path": str(base_bundle_path.resolve()),
            "linear_bundle_path": str(linear_bundle_path.resolve()),
            "development_counts": counts,
            "trials": events,
            "selected_indices": winners,
            "complexity": complexity,
            "candidate_order": list(CANDIDATES),
            "candidates": candidates,
            "files": _inventory(output),
            "data_inputs": seals,
            "process_cpu_seconds": budget.elapsed(),
            "training_calls": 12,
            "validation_candidates": 48,
            "linear_training_calls": 0,
            "confirmation_records_read": False,
        }
        _assets(output, report, protocol, load_assets=False)
        budget.check()
        _verify_inputs(seals)
        if (
            source != _source_snapshot()
            or runtime != _runtime_seal()
            or file_sha256(protocol_path) != protocol_hash
            or _inventory(output) != report["files"]
        ):
            raise ValueError("budget development source/runtime/protocol changed")
        report["process_cpu_seconds"] = budget.elapsed()
        _publish(output, "fit", report)
        return report
    except BaseException as error:
        _failure(output, error)
        raise


def confirm_budget_study(protocol_path, data_path, fitted_dir, output, *, acquire_data=None):
    protocol_path, fitted_dir, output = map(Path, (protocol_path, fitted_dir, output))
    if output.exists():
        raise FileExistsError("budget confirmation generation already exists")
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
        seals = _seal_inputs((path, path.parent / "provenance.json"))
        adapter = {
            "role_manifest_sha256": {
                "confirmation": protocol["role_manifests"]["confirmation"]["sha256"]
            }
        }
        records, input_hash = _acquired_role(path, manifest, adapter, "confirmation")
        report = evaluate_temporal(
            records,
            _predictions(models, maps, records, case_prefix="budget"),
            baseline=protocol["primary_baseline"],
        )
        report["primary_comparison"] = report["comparisons"][protocol["primary_candidate"]]
        report["provenance"] = {
            **claim,
            "confirmation_input_sha256": input_hash,
            "source_tree": fit["source_tree"],
            "candidate_bundle_ids": {k: v["bundle_id"] for k, v in fit["candidates"].items()},
            "selected_indices": fit["selected_indices"],
            "training_scope": "12 shared trajectories; budget-specific tune selections, not training replicates",
        }
        _verify_fit(protocol_path, fitted_dir, load_assets=False)
        _verify_inputs(seals)
        if _stage(fitted_dir, "fit")[1] != fit_hash:
            raise ValueError("budget fit seal changed during confirmation")
        write_json(output / "report.json", report)
        write_json(
            output / "complete.json",
            {"report_sha256": file_sha256(output / "report.json"), **claim},
        )
        return report
    except BaseException as error:
        _failure(output, error)
        raise
