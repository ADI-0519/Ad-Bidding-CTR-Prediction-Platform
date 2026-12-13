"""Sealed synthetic study inputs shared by study tests, not research evidence."""

import copy
import json
from pathlib import Path

import pytest
import xgboost as xgb

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.calibration import FIT_SETTINGS
from ctr_platform.model import load_bundle
from ctr_platform.training import LR_FIT_SETTINGS, TrainingConfig, train
from tests.support import fixture_splits


def encoded_records(manifest):
    records = []
    for entry in manifest["selection"]:
        for shard in entry["shards"]:
            for index in range(shard["rows_to_select"]):
                records.append(
                    {
                        "event_id": f"criteo/{entry['day']}/{Path(shard['path']).name}/{index}",
                        "event_time": entry["day"] + "T00:00:00Z",
                        "label": int((index % 2) != (index % 5 == 0)),
                        "features": {
                            "site": "news" if index % 2 else "shop",
                            "count": float(index % 7),
                        },
                    }
                )
    return b"".join(canonical_json(item) + b"\n" for item in records)


@pytest.fixture(name="frontier_input")
def sealed_frontier_input(tmp_path):
    old = json.loads(
        (Path(__file__).resolve().parents[1] / "configs/ml-followup-protocol.json").read_bytes()
    )
    for day in old["selection"]:
        for shard in day["shards"]:
            shard["rows_to_select"] = 8
    old["intended_rows"] = 128
    prepared = tmp_path / "prepared"
    prepared.mkdir()
    write_json(prepared / "protocol.json", old)
    roles = {}
    for role in ("fit", "tune", "calibrate", "test"):
        selected = [d for d in old["selection"] if d["day"] in old["splits"][role]]
        count = sum(s["rows_to_select"] for d in selected for s in d["shards"])
        path = prepared / (role + ".jsonl")
        if role != "test":
            path.write_bytes(encoded_records({"selection": selected}))
        roles[role] = {
            "file": path.name,
            "count": count,
            "sha256": file_sha256(path) if role != "test" else "0" * 64,
        }
    write_json(
        prepared / "prepared.json",
        {
            "format_version": 1,
            "protocol": old,
            "protocol_sha256": file_sha256(prepared / "protocol.json"),
            "roles": roles,
        },
    )
    parent = tmp_path / "development/bundle"
    data = fixture_splits()
    train(
        data,
        {"source": "synthetic fixture"},
        parent,
        TrainingConfig(n_features=128, max_rounds=4, early_stopping_rounds=2),
    )
    original = load_bundle(parent)
    matrix = original.encoder.transform([record.features for record in data["fit"]])
    booster = xgb.train(
        {"objective": "binary:logistic", "nthread": 1, "max_depth": 2, "seed": 20261210},
        xgb.DMatrix(matrix, label=[r.label for r in data["fit"]]),
        num_boost_round=400,
    )
    booster.save_model(parent / "xgboost.ubj")
    manifest = json.loads((parent / "manifest.json").read_bytes())
    manifest["files"]["xgboost.ubj"] = file_sha256(parent / "xgboost.ubj")
    (parent / "manifest.json").write_bytes(canonical_json(manifest))
    bundle = load_bundle(parent)
    write_json(
        parent.parent / "selection.json",
        {
            "bundle_id": bundle.bundle_id,
            "prepared_sha256": file_sha256(prepared / "prepared.json"),
            "protocol_sha256": file_sha256(prepared / "protocol.json"),
        },
    )
    write_json(
        parent.parent / "selection-complete.json",
        {
            "bundle_id": bundle.bundle_id,
            "selection_sha256": file_sha256(parent.parent / "selection.json"),
        },
    )
    fresh = {
        "protocol_version": 1,
        "source": old["source"],
        "revision": old["revision"],
        "seed": 20261210,
        "selection": [],
    }
    for day in ("2015-02-28", "2015-03-01", "2015-03-02"):
        entry = copy.deepcopy(old["selection"][0])
        entry["day"] = day
        entry["listing_url"] = entry["listing_url"].replace("2015-02-15", day)
        for shard in entry["shards"]:
            shard["path"] = shard["path"].replace("2015-02-15", day)
        fresh["selection"].append(entry)
    fresh["intended_rows"] = 48
    fresh["selected_source_bytes"] = sum(
        s["bytes"] for d in fresh["selection"] for s in d["shards"]
    )
    manifest_path = tmp_path / "confirmation-manifest.json"
    write_json(manifest_path, fresh)
    final = tmp_path / "confirmation-source"
    final.mkdir()
    records = final / "records.jsonl"
    records.write_bytes(encoded_records(fresh))
    write_json(
        final / "provenance.json",
        {
            "sampler_version": "python-random-sample-sorted-v1",
            "manifest": fresh,
            "manifest_sha256": file_sha256(manifest_path),
            "total_rows": 48,
            "canonical_sha256": file_sha256(records),
        },
    )
    protocol = {
        "protocol_version": 1,
        "source": fresh["source"],
        "revision": fresh["revision"],
        "seed": 20261210,
        "prefix_rounds": [25, 100, 200, 400],
        "methods": ["raw", "sigmoid"],
        "lr_cs": [0.001, 0.01, 0.1, 1.0, 10.0],
        "lr_fit_settings": dict(LR_FIT_SETTINGS),
        "fit_settings": dict(FIT_SETTINGS),
        "cpu_budget_seconds": 1800,
        "prepared_manifest_sha256": file_sha256(prepared / "prepared.json"),
        "base_bundle_manifest_sha256": file_sha256(parent / "manifest.json"),
        "base_selection_sha256": file_sha256(parent.parent / "selection.json"),
        "base_selection_complete_sha256": file_sha256(parent.parent / "selection-complete.json"),
        "role_manifests": {
            "confirmation": {"path": manifest_path.name, "sha256": file_sha256(manifest_path)}
        },
        "role_manifest_sha256": {"confirmation": file_sha256(manifest_path)},
        "max_source_bytes": 1_000_000_000,
        "primary_candidate": "prefix100_sigmoid",
        "primary_baseline": "prefix400_sigmoid",
        "candidate_order": [
            f"prefix{n:03d}_{method}" for n in (25, 100, 200, 400) for method in ("raw", "sigmoid")
        ]
        + ["logistic_regression"],
    }
    path = tmp_path / "frontier-protocol.json"
    write_json(path, protocol)
    return path, prepared, parent, records
