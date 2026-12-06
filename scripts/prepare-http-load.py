"""Prepare one immutable, bounded HTTP load fixture using shared project logic."""

import argparse
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from ctr_platform.api import BidRequest, PredictionRequest
from ctr_platform.artifacts import file_sha256, write_json
from ctr_platform.bidding import bid_from_ctr
from ctr_platform.data import parse_record
from ctr_platform.model import load_bundle

SCRIPT_PATH = Path(__file__).with_name("http-load.js").resolve()
BID_POLICY = {
    "value_per_click_micros": 1_000_000,
    "max_bid_cpm_micros": 1_000_000_000,
    "floor_cpm_micros": 0,
    "currency": "USD",
}


def prepare(
    data: Path,
    bundle_path: Path,
    output: Path,
    *,
    rows: int = 256,
    endpoint: str = "/predict",
    base_url: str = "http://127.0.0.1:8000",
    rate: int = 100,
    warmup_seconds: int = 5,
    measure_seconds: int = 20,
    preallocated_vus: int = 256,
    max_vus: int = 512,
) -> Path:
    for name, value, low, high in (
        ("rows", rows, 1, 4096),
        ("rate", rate, 1, 100000),
        ("warmup_seconds", warmup_seconds, 0, 120),
        ("measure_seconds", measure_seconds, 1, 3600),
        ("preallocated_vus", preallocated_vus, 1, 2048),
        ("max_vus", max_vus, 1, 2048),
    ):
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{name} must be an integer within [{low},{high}]")
    if preallocated_vus > max_vus:
        raise ValueError("preallocated_vus cannot exceed max_vus")
    if endpoint not in ("/predict", "/bid"):
        raise ValueError("endpoint must be /predict or /bid")
    target = urlsplit(base_url)
    if (
        target.scheme not in ("http", "https")
        or not target.netloc
        or target.query
        or target.fragment
    ):
        raise ValueError("base_url must be an absolute HTTP(S) service URL")
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"HTTP run output already exists: {output}")
    data, bundle_path = Path(data), Path(bundle_path)
    bundle = load_bundle(bundle_path)
    selected = []
    seen = set()
    with data.open("rb") as stream:
        for _ in range(rows):
            line = stream.readline()
            if not line:
                raise ValueError("insufficient canonical rows for the requested fixture")
            record = parse_record(line)
            if record.event_id in seen:
                raise ValueError("duplicate canonical source identity in fixture")
            seen.add(record.event_id)
            bundle.validate_row(record.features)
            if endpoint == "/predict":
                PredictionRequest(request_id="fixture", features=[record.features])
            else:
                BidRequest(request_id="fixture", features=record.features, **BID_POLICY)
            selected.append(record)
    expected = bundle.predict([record.features for record in selected])
    fixture = []
    money = {name: value for name, value in BID_POLICY.items() if name != "currency"}
    for record, probability in zip(selected, expected, strict=True):
        probability = float(probability)
        decision = bid_from_ctr(probability, **money)
        fixture.append(
            {
                "source_id": record.event_id,
                "features": record.features,
                "expected_probability": probability,
                "expected_bid": {**asdict(decision), "currency": "USD"},
            }
        )
    output.mkdir(parents=True)
    fixture_path = output / "fixture.json"
    write_json(fixture_path, fixture)
    plan = {
        "format_version": 1,
        "run_id": uuid4().hex,
        "base_url": base_url.rstrip("/"),
        "endpoint": endpoint,
        "rate": rate,
        "warmup_seconds": warmup_seconds,
        "measure_seconds": measure_seconds,
        "grace_seconds": 1,
        "deadline_ms": 100,
        "request_timeout_ms": 100,
        "preallocated_vus": preallocated_vus,
        "max_vus": max_vus,
        "bundle_id": bundle.bundle_id,
        "bundle_manifest_sha256": file_sha256(bundle_path / "manifest.json"),
        "source_sha256": file_sha256(data),
        "fixture_path": fixture_path.as_posix(),
        "fixture_sha256": file_sha256(fixture_path),
        "fixture_rows": len(fixture),
        "script_path": SCRIPT_PATH.as_posix(),
        "script_sha256": file_sha256(SCRIPT_PATH),
        "bid_policy": BID_POLICY,
        "candidate_count": 1,
        "selection": "First N validated canonical rows; entire source hashed, remaining rows not parsed",
        "scope": "Repeated feature corpus for systems load; no labels sent; not independent ML observations",
    }
    plan_path = output / "run-plan.json"
    write_json(plan_path, plan)
    return plan_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--endpoint", choices=("/predict", "/bid"), default="/predict")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    for name, default in (
        ("rows", 256),
        ("rate", 100),
        ("warmup-seconds", 5),
        ("measure-seconds", 20),
        ("preallocated-vus", 256),
        ("max-vus", 512),
    ):
        parser.add_argument(f"--{name}", type=int, default=default)
    args = vars(parser.parse_args())
    data, bundle, output = args.pop("data"), args.pop("bundle"), args.pop("output")
    print(prepare(data, bundle, output, **args))


if __name__ == "__main__":
    main()
