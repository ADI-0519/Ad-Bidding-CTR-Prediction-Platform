"""Small shared deterministic fixtures; deliberately separate from real datasets."""

import json
from pathlib import Path

from ctr_platform.data import Record, parse_timestamp


def fixture_splits(records_per_split: int = 80) -> dict[str, list[Record]]:
    return {
        name: [
            Record(
                event_id=f"{name}-{index}",
                event_time=parse_timestamp(f"2020-01-0{day}T00:00:00Z"),
                label=index % 2,
                features={"site": "news" if index % 2 else "shop", "count": float(index % 7)},
            )
            for index in range(records_per_split)
        ]
        for day, name in enumerate(("fit", "tune", "calibrate", "test"), start=1)
    }


def write_fixture(directory: Path) -> tuple[Path, Path]:
    dataset, config = directory / "records.jsonl", directory / "splits.json"
    with dataset.open("w", encoding="utf-8") as stream:
        for records in fixture_splits().values():
            for record in records:
                stream.write(
                    json.dumps(
                        {
                            "event_id": record.event_id,
                            "event_time": record.event_time.isoformat().replace("+00:00", "Z"),
                            "label": record.label,
                            "features": record.features,
                        }
                    )
                    + "\n"
                )
    config.write_text(
        json.dumps(
            {
                "fit_start": "2020-01-01T00:00:00Z",
                "tune_start": "2020-01-02T00:00:00Z",
                "calibrate_start": "2020-01-03T00:00:00Z",
                "test_start": "2020-01-04T00:00:00Z",
                "test_end": "2020-01-05T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    return dataset, config
