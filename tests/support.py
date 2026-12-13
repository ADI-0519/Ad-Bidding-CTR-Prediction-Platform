"""Small shared deterministic fixtures; deliberately separate from real datasets."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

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


class FakeProcess:
    def __init__(self):
        self.mask = [8, 9]
        self.assignments = []
        self.fail_restore = False

    def cpu_affinity(self, mask=None):
        if mask is None:
            return list(self.mask)
        if self.fail_restore and mask == [8, 9]:
            raise OSError("restore failed")
        self.assignments.append(list(mask))
        self.mask = list(mask)

    def memory_info(self):
        return SimpleNamespace(rss=4096)


def ledger(version=2):
    cgroup = {"cpuset_cpus": "0,2", "cpu_max": "200000 100000", "memory_max": "2147483648"}
    result = {
        "format_version": version,
        "bootstrap_servers": "127.0.0.1:9094",
        "image_digest": "apache/kafka@sha256:" + "a" * 64,
        "compose_configuration": {"services": {"kafka": {"image": "pinned"}}},
        "resources": {"broker": copy.deepcopy(cgroup), "runner": copy.deepcopy(cgroup)},
        "inspect": {"actual": "preserved, not trusted as a schema substitute"},
    }
    if version == 2:
        result["resources"]["broker"]["kind"] = "cgroup_v2"
        result["resources"]["runner"] = {
            "kind": "native_host_affinity",
            "source_cpu_ids": [0, 2],
            "worker_cpu_ids": [4, 6],
            "cpu_max": None,
            "memory_max": None,
            "limits_status": "unverified",
            "host": {
                "platform": "Windows-observed",
                "processor": "",
                "logical_cpus": 8,
                "physical_cpus_reported": 4,
                "ram_bytes": 16_000_000_000,
            },
        }
    return result
