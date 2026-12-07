"""Complete-study run-level statistics and optional standard research figures."""

import json
import math
from pathlib import Path
from statistics import mean, median, stdev

from scipy.stats import t

from ctr_platform.artifacts import canonical_json, file_sha256, write_json
from ctr_platform.benchmark import (
    validate_limits,
    validate_source_encoding_mode,
    validate_source_poll_tail_ns,
)
from ctr_platform.resource_observer import validate_resource_monitor_mode


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def _statistics(values: list[float]) -> dict:
    average = mean(values) if values else None
    interval = None
    if len(values) >= 2:
        radius = float(t.ppf(0.975, len(values) - 1)) * stdev(values) / math.sqrt(len(values))
        interval = [average - radius, average + radius]
    return {
        "count": len(values),
        "mean": average,
        "median": median(values) if values else None,
        "min": min(values) if values else None,
        "max": max(values) if values else None,
        "ci95": interval,
    }


def _lag_statistics(times: list[float], values: list[float]) -> dict:
    slope = None
    if len(times) >= 2:
        center = mean(times)
        denominator = math.fsum((value - center) ** 2 for value in times)
        if denominator:
            value_center = mean(values)
            slope = (
                math.fsum(
                    (x - center) * (y - value_center) for x, y in zip(times, values, strict=True)
                )
                / denominator
            )
    return {
        "start": values[0] if values else None,
        "end": values[-1] if values else None,
        "max": max(values) if values else None,
        "slope_per_second": slope,
    }


def _resources(path: Path, summary: dict) -> dict:
    result = {
        "available": path.is_file(),
        "complete_sample_count": 0,
        "errors": [],
        "timeline": [],
        "worker_rss_sum_bytes": {"start": None, "end": None, "peak": None},
        "worker_cpu_core_seconds_per_elapsed_second": None,
        "cpu_population": "sum of worker process user+system CPU deltas / elapsed sample seconds; average cores, not percent",
        "rss_population": "sum of worker RSS; shared pages may be counted more than once",
    }
    if not path.is_file():
        result["errors"].append("resource trace missing")
        result["total_lag"] = _lag_statistics([], [])
        result["partitions"] = {}
        return result
    result["sha256"] = file_sha256(path)
    clock = summary.get("measurement_clock", {})
    start, end = clock.get("measure_start_monotonic_ns"), clock.get("measure_end_monotonic_ns")
    if type(start) is not int or type(end) is not int or end <= start:
        result["errors"].append("missing or invalid measurement window")
        result["total_lag"] = _lag_statistics([], [])
        result["partitions"] = {}
        return result
    expected_partitions = summary.get("experiment", {}).get("partitions")
    selected = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
                stamp = row.get("monotonic_ns")
                if type(stamp) is not int:
                    raise ValueError("missing monotonic timestamp")
                if not start <= stamp < end:
                    continue
                if row.get("error") or row.get("lag_sample_complete") is not True:
                    continue
                partitions = row.get("partitions", [])
                if not partitions or (
                    expected_partitions is not None and len(partitions) != expected_partitions
                ):
                    raise ValueError("incomplete partition coverage")
                ids = [item["partition"] for item in partitions]
                if len(set(ids)) != len(ids):
                    raise ValueError("duplicate partition IDs")
                lags = {str(item["partition"]): _finite(item.get("lag")) for item in partitions}
                if any(value is None or value < 0 for value in lags.values()):
                    raise ValueError("invalid lag")
                workers = row.get("workers", [])
                if not workers:
                    raise ValueError("worker resource samples missing")
                rss = [_finite(item.get("rss_bytes")) for item in workers]
                cpu = [_finite(item.get("cpu_seconds")) for item in workers]
                if any(value is None or value < 0 for value in rss + cpu):
                    raise ValueError("invalid worker resource value")
                selected.append(
                    {
                        "seconds": (stamp - start) / 1e9,
                        "total_lag": sum(lags.values()),
                        "partitions": lags,
                        "worker_rss_sum_bytes": sum(rss),
                        "worker_cpu_seconds": sum(cpu),
                        "worker_pids": sorted(item["pid"] for item in workers),
                    }
                )
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                result["errors"].append(f"resource line {line_number}: {error}")
    selected.sort(key=lambda row: row["seconds"])
    result["timeline"] = selected
    result["complete_sample_count"] = len(selected)
    times = [row["seconds"] for row in selected]
    result["total_lag"] = _lag_statistics(times, [row["total_lag"] for row in selected])
    partition_ids = sorted({name for row in selected for name in row["partitions"]})
    result["partitions"] = {
        name: _lag_statistics(
            [row["seconds"] for row in selected if name in row["partitions"]],
            [row["partitions"][name] for row in selected if name in row["partitions"]],
        )
        for name in partition_ids
    }
    if selected:
        result["worker_rss_sum_bytes"] = {
            "start": selected[0]["worker_rss_sum_bytes"],
            "end": selected[-1]["worker_rss_sum_bytes"],
            "peak": max(row["worker_rss_sum_bytes"] for row in selected),
        }
    if len(selected) >= 2 and times[-1] > times[0]:
        same_pids = all(row["worker_pids"] == selected[0]["worker_pids"] for row in selected)
        monotonic_cpu = all(
            left["worker_cpu_seconds"] <= right["worker_cpu_seconds"]
            for left, right in zip(selected[:-1], selected[1:], strict=True)
        )
        if same_pids and monotonic_cpu:
            result["worker_cpu_core_seconds_per_elapsed_second"] = (
                selected[-1]["worker_cpu_seconds"] - selected[0]["worker_cpu_seconds"]
            ) / (times[-1] - times[0])
        else:
            result["errors"].append("worker PID set changed or cumulative CPU counter reset")
    return result


_IDENTITY_FIELDS = ("bundle_id", "source_sha256", "source_tree_sha256")
_RUNTIME_FIELDS = ("python", "platform", "packages", "librdkafka")
_CONTROL_FIELDS = (*_IDENTITY_FIELDS, "runtime", "partitions", "broker_environment_sha256")
_COMMON_FIELDS = ("warmup_seconds", "measure_seconds", "drain_seconds", "ttl_ms", "max_records")
_ALLOCATION_FIELDS = ("source_cpu_ids", "worker_cpu_ids", "bootstrap_servers")
_CASE_DEFAULTS = {
    "batch_wait_ms": 5,
    "scoring_mode": "vectorized",
    "source_encoding_mode": "per_record",
    "resource_monitor_mode": "thread",
    "source_poll_tail_ns": 0,
    "audit_writer_mode": "shared",
    "audit_buffer_bytes": 8192,
}


def _present_control(name: str, value: object) -> bool:
    if name in _IDENTITY_FIELDS:
        return isinstance(value, str) and bool(value.strip())
    return value is not None


def _controls_known(run: dict) -> bool:
    return run.get("comparison_controls_valid") is True and all(
        _present_control(name, run.get(name)) for name in _CONTROL_FIELDS
    )


def _control_inventory(runs: list[dict]) -> tuple[dict, bool, bool]:
    controls = {}
    for name in _CONTROL_FIELDS:
        # Canonical keys allow recorded runtime dictionaries to be deduplicated
        # without treating package insertion order as a different environment.
        values = {
            json.dumps(row[name], sort_keys=True): row[name]
            for row in runs
            if _present_control(name, row.get(name))
        }
        controls[name] = [values[key] for key in sorted(values)]
    unknown = not runs or any(not _controls_known(row) for row in runs)
    consistent = not unknown and all(len(values) == 1 for values in controls.values())
    return controls, unknown, consistent


def _comparison_errors(left: dict, right: dict) -> list[str]:
    errors = [
        f"{role} comparison controls are incomplete or do not match the plan"
        for role, run in (("baseline", left), ("treatment", right))
        if run.get("comparison_controls_valid") is not True
    ]
    for name in _CONTROL_FIELDS:
        if not _present_control(name, left.get(name)) or not _present_control(
            name, right.get(name)
        ):
            errors.append(f"{name} is missing or invalid in one or both paired runs")
        elif name == "runtime":
            for field in _RUNTIME_FIELDS:
                if left[name][field] != right[name][field]:
                    errors.append(f"runtime.{field} differs between paired runs")
        elif left[name] != right[name]:
            errors.append(f"{name} differs between paired runs")
    return errors


def _normalized_sha256(value: object) -> str | None:
    if (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdefABCDEF" for character in value)
    ):
        return value.lower()
    return None


def _environment_controls(metadata: dict, errors: list[str]) -> dict:
    result = {"runtime": None, "partitions": None, "broker_environment_sha256": None}
    runtime = metadata.get("runtime")
    normalized = {}
    for field in _RUNTIME_FIELDS:
        value = runtime.get(field) if isinstance(runtime, dict) else None
        if field == "packages":
            valid = (
                isinstance(value, dict)
                and bool(value)
                and all(
                    isinstance(name, str)
                    and bool(name.strip())
                    and isinstance(version, str)
                    and bool(version.strip())
                    for name, version in value.items()
                )
            )
        else:
            valid = isinstance(value, str) and bool(value.strip())
        if valid:
            normalized[field] = value
        else:
            errors.append(f"runtime.{field} is missing or invalid")
    if len(normalized) == len(_RUNTIME_FIELDS):
        result["runtime"] = normalized
    partitions = metadata.get("partitions")
    if type(partitions) is int and partitions > 0:
        result["partitions"] = partitions
    else:
        errors.append("partitions is missing or invalid")
    fingerprint = _normalized_sha256(metadata.get("broker_environment_sha256"))
    if fingerprint is not None:
        result["broker_environment_sha256"] = fingerprint
    else:
        errors.append("broker_environment_sha256 is missing or invalid")
    return result


def _matches_planned(name: str, actual: object, expected: object) -> bool:
    if name == "source_poll_tail_ns":
        try:
            return validate_source_poll_tail_ns(actual) == validate_source_poll_tail_ns(expected)
        except (ValueError, TypeError):
            return False
    if name in ("source_encoding_mode", "resource_monitor_mode"):
        validator = (
            validate_source_encoding_mode
            if name == "source_encoding_mode"
            else validate_resource_monitor_mode
        )
        try:
            return validator(actual) == validator(expected)
        except (ValueError, TypeError):
            return False
    if name == "bootstrap_servers":
        return (
            isinstance(actual, str)
            and bool(actual.strip())
            and isinstance(expected, str)
            and bool(expected.strip())
            and actual == expected
        )
    if name in ("source_cpu_ids", "worker_cpu_ids"):

        def mask(value):
            if value is None:
                return None
            if (
                not isinstance(value, list)
                or not value
                or any(type(cpu) is not int or cpu < 0 for cpu in value)
                or len(set(value)) != len(value)
            ):
                raise ValueError("invalid CPU mask")
            return sorted(value)

        try:
            return mask(actual) == mask(expected)
        except ValueError:
            return False
    # Python's True == 1 must not turn corrupted timing metadata into a match.
    if isinstance(actual, bool) or isinstance(expected, bool):
        return False
    return actual == expected


def _read_run(root: Path, entry: dict, case: dict, study: dict) -> dict:
    directory = (root / entry["relative_output"]).resolve()
    if (
        directory == root
        or not directory.is_relative_to(root)
        or Path(entry["relative_output"]).is_absolute()
    ):
        raise ValueError("run output must be a relative path inside the study root")
    result = {
        "repeat": entry["repeat"],
        "relative_output": entry["relative_output"],
        "status": "incomplete",
        "valid": False,
        "audit_valid": None,
        "comparison_controls_valid": False,
        "errors": [],
        "goodput": None,
        "p99_ms": None,
        "deadline_success": None,
        "resources": None,
    }
    path = directory / "experiment.json"
    if not path.is_file():
        result["errors"].append("experiment summary missing")
        failure = directory / "failure.json"
        if failure.is_file():
            result["failure_sha256"] = file_sha256(failure)
        return result
    result["experiment_sha256"] = file_sha256(path)
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
        result["goodput"] = _finite(summary["rates_per_second"]["deadline_valid_goodput"])
        result["p99_ms"] = _finite(summary["latency_ms"]["p99"])
        result["deadline_success"] = _finite(summary["service_deadline_success"])
        if result["goodput"] is None:
            raise ValueError("goodput is absent or nonfinite")
        result["audit_valid"] = summary.get("claim_valid") is True
        result["valid"] = result["audit_valid"]
        metadata = summary.get("experiment", {})
        if not isinstance(metadata, dict):
            raise ValueError("experiment metadata must be an object")
        requested = metadata.get("requested", {})
        if not isinstance(requested, dict):
            requested = {}
            result["errors"].append("requested controls are missing or invalid")
        # Invalid untrusted metadata must not poison the strict final report.
        # The raw summary remains hash-addressed; finite metrics above survive.
        canonical_json(requested)
        result["requested"] = requested
        result["bundle_id"] = summary.get("bundle_id")
        result["source_sha256"] = summary.get("source_sha256")
        result["source_tree_sha256"] = metadata.get("source_tree", {}).get("sha256")
        if any(not _present_control(name, result[name]) for name in _IDENTITY_FIELDS):
            result["errors"].append("model, source or code identity is missing or invalid")
        result.update(_environment_controls(metadata, result["errors"]))
        planned_broker = _normalized_sha256(study.get("broker_environment_sha256"))
        if planned_broker is None:
            result["errors"].append("planned broker_environment_sha256 is missing or invalid")
        elif result["broker_environment_sha256"] != planned_broker:
            result["errors"].append("broker_environment_sha256 differs from frozen study plan")
        common = study.get("common", {})
        for label, controls, rate in (
            ("planned shared", common, case.get("rate")),
            ("requested", requested, requested.get("rate")),
        ):
            values = controls if isinstance(controls, dict) else {}
            try:
                validate_limits(rate, **{name: values.get(name) for name in _COMMON_FIELDS})
            except (ValueError, TypeError, OverflowError) as error:
                result["errors"].append(f"{label} numeric controls invalid: {error}")
        for name in (*_COMMON_FIELDS, *_ALLOCATION_FIELDS):
            planned = common if name in _COMMON_FIELDS else study
            if not isinstance(planned, dict) or name not in planned:
                result["errors"].append(f"planned shared control {name} is missing")
            elif name not in requested or not _matches_planned(
                name, requested[name], planned[name]
            ):
                result["errors"].append(f"requested {name} is missing or differs from shared plan")
        for name in ("rate", "workers", "batch_size", *_CASE_DEFAULTS):
            expected = case.get(name, _CASE_DEFAULTS.get(name))
            if (
                name not in requested
                or expected is None
                or not _matches_planned(name, requested[name], expected)
            ):
                result["errors"].append(f"requested {name} differs from planned case")
        result["comparison_controls_valid"] = not result["errors"]
        result["valid"] = result["valid"] and result["comparison_controls_valid"]
        result["status"] = "valid" if result["valid"] else "invalid"
        result["resources"] = _resources(directory / "resources.jsonl", summary)
        if result["resources"]["complete_sample_count"] < 1 or result["resources"]["errors"]:
            result["valid"] = False
            result["status"] = "invalid_resource_evidence"
            result["errors"].append("resource evidence is incomplete or incoherent")
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        result["status"] = "invalid_artifact"
        result["errors"].append(f"experiment summary invalid: {error}")
        result["valid"] = False
    return result


def analyze_study(root_dir: Path, output_dir: Path) -> dict:
    """Describe every scheduled run; incomplete/invalid cases cannot certify capacity."""
    root, output = Path(root_dir).resolve(), Path(output_dir)
    if output.exists():
        raise FileExistsError(f"analysis output exists: {output}")
    plan_path = root / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("format_version") != 1:
        raise ValueError("unsupported study plan version")
    definitions = plan["config"]["cases"]
    cases = {}
    for definition in definitions:
        name = definition["case_id"]
        if not isinstance(name, str) or not name.strip() or name in cases:
            raise ValueError("invalid or duplicate planned case ID")
        cases[name] = {"config": definition, "runs": []}
    seen = set()
    for entry in plan["schedule"]:
        name, repeat = entry["case_id"], entry["repeat"]
        if name not in cases or type(repeat) is not int or repeat < 0:
            raise ValueError("schedule references an invalid case or repeat")
        if (name, repeat) in seen:
            raise ValueError("duplicate case/repeat schedule entry")
        seen.add((name, repeat))
        cases[name]["runs"].append(_read_run(root, entry, cases[name]["config"], plan["config"]))
    for case in cases.values():
        runs = sorted(case["runs"], key=lambda row: row["repeat"])
        case["runs"] = runs
        values = [row["goodput"] for row in runs if row["goodput"] is not None]
        p99 = [row["p99_ms"] for row in runs if row["p99_ms"] is not None]
        success = [row["deadline_success"] for row in runs if row["deadline_success"] is not None]
        resource_complete = bool(runs) and all(
            row["resources"]
            and row["resources"]["complete_sample_count"] > 0
            and not row["resources"]["errors"]
            for row in runs
        )
        _, controls_unknown, controls_consistent = _control_inventory(runs)
        case.update(
            {
                "n": len(runs),
                "observed_count": len(values),
                "valid_count": sum(row["valid"] for row in runs),
                "invalid_count": sum(row["status"] not in ("valid", "incomplete") for row in runs),
                "incomplete_count": sum(row["status"] == "incomplete" for row in runs),
                "goodput": _statistics(values),
                "p99_ms_mean": mean(p99) if p99 else None,
                "p99_run_count": len(p99),
                "deadline_success_mean": mean(success) if success else None,
                "deadline_success_run_count": len(success),
                "resource_evidence_complete": resource_complete,
                "controls_unknown": controls_unknown,
                "controls_consistent": controls_consistent,
                "evidence_complete": resource_complete
                and controls_consistent
                and all(row["valid"] for row in runs),
            }
        )
    contrasts = {}
    baseline_name = plan["config"].get("baseline_case")
    if baseline_name is not None:
        if baseline_name not in cases:
            raise ValueError("baseline_case is not a planned case")
        baseline = cases[baseline_name]
        baseline_runs = {row["repeat"]: row for row in baseline["runs"]}
        for name, case in cases.items():
            if name == baseline_name:
                continue
            if case["config"].get("rate") != baseline["config"].get("rate"):
                contrasts[name] = {
                    "status": "not_comparable",
                    "reason": "offered rates differ",
                    "n": 0,
                }
                continue
            available, missing = [], []
            treatment = {row["repeat"]: row for row in case["runs"]}
            for repeat in sorted(set(baseline_runs) | set(treatment)):
                left, right = baseline_runs.get(repeat), treatment.get(repeat)
                if (
                    left is None
                    or right is None
                    or left["goodput"] is None
                    or right["goodput"] is None
                ):
                    missing.append(repeat)
                else:
                    comparison_errors = _comparison_errors(left, right)
                    available.append(
                        {
                            "repeat": repeat,
                            "difference": right["goodput"] - left["goodput"],
                            "valid": left["valid"] and right["valid"] and not comparison_errors,
                            "controls_match": not comparison_errors,
                            "comparison_errors": comparison_errors
                            + [f"baseline: {error}" for error in left["errors"]]
                            + [f"treatment: {error}" for error in right["errors"]],
                        }
                    )
            contrasts[name] = {
                "status": "descriptive",
                "baseline_case": baseline_name,
                "direction": "treatment minus baseline predictions/second",
                "n": len(available),
                "valid_pair_count": sum(row["valid"] for row in available),
                "missing_pair_repeats": missing,
                "pairs": available,
                "goodput_difference": _statistics([row["difference"] for row in available]),
            }
    all_runs = [row for case in cases.values() for row in case["runs"]]
    controls, controls_unknown, controls_consistent = _control_inventory(all_runs)
    controller_status = None
    controller_complete = True
    controller_path = root / "study_status.json"
    if controller_path.is_file():
        try:
            controller_status = json.loads(controller_path.read_text(encoding="utf-8"))
            controller_complete = (
                isinstance(controller_status, dict)
                and controller_status.get("all_evidence_valid") is True
                and controller_status.get("failed") == 0
                and controller_status.get("incomplete") == 0
                and controller_status.get("scheduled") == len(plan["schedule"])
            )
        except (ValueError, TypeError):
            controller_complete = False
            controller_status = {"error": "invalid controller status artifact"}
    report = {
        "format_version": 1,
        "study_root": str(root),
        "plan_sha256": file_sha256(plan_path),
        "study_config": plan["config"],
        "cases": cases,
        "contrasts": contrasts,
        "controls": controls,
        "controls_consistent": controls_consistent,
        "controls_unknown": controls_unknown,
        "controller_status": controller_status,
        "controller_evidence_complete": controller_complete
        if controller_status is not None
        else None,
        "evidence_complete": bool(cases)
        and controls_consistent
        and controller_complete
        and all(case["evidence_complete"] for case in cases.values()),
        "statistics_population": "all available finite run metrics, including audit-invalid runs; missing runs are not imputed",
        "ci_method": "two-sided Student-t 95% CI for the mean across independent runs; n<2 yields null",
        "ci_assumptions": "independent approximately normal run effects; intervals do not remove drift or systematic bias",
        "p99_population": "mean of per-run p99 values, not a pooled request p99; individual values remain visible",
        "resource_population": "error-free complete samples inside each half-open measurement window; slopes are descriptive",
        "replay_note": "fixed payload corpus and stable occurrence keys; repeated system runs are not independent new ML examples",
        "interpretation": "audit completeness is not SLO attainment or proof of sustained capacity; no required positive gain",
    }
    output.mkdir(parents=True)
    write_json(output / "analysis.json", report)
    return report


def render_study(report: dict, output_dir: Path) -> list[Path]:
    """Explicitly export standard SVG/PNG plots; requires the research extras."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    output = Path(output_dir)
    names = ("goodput", "latency", "lag")
    paths = [output / f"{name}.{extension}" for name in names for extension in ("svg", "png")]
    if any(path.exists() for path in paths):
        raise FileExistsError("research figure output already exists")
    output.mkdir(parents=True, exist_ok=True)
    labels = list(report["cases"])
    figures = {
        name: Figure(figsize=(max(7, len(labels) * 1.5), 4.8), constrained_layout=True)
        for name in names
    }
    axes = {name: figure.subplots() for name, figure in figures.items()}
    for index, name in enumerate(labels):
        case = report["cases"][name]
        stats = case["goodput"]
        if stats["mean"] is not None:
            bar = axes["goodput"].bar(index, stats["mean"], color="#4477AA")
            if not case["evidence_complete"]:
                bar[0].set_hatch("//")
            if stats["ci95"] is not None:
                axes["goodput"].errorbar(
                    index,
                    stats["mean"],
                    yerr=[[stats["mean"] - stats["ci95"][0]], [stats["ci95"][1] - stats["mean"]]],
                    color="black",
                    capsize=4,
                    fmt="none",
                )
        else:
            axes["goodput"].text(index, 0, "missing", ha="center", va="bottom")
        for run in case["runs"]:
            if run["goodput"] is not None:
                axes["goodput"].scatter(
                    index,
                    run["goodput"],
                    color="black" if run["valid"] else "#CC3311",
                    marker="o" if run["valid"] else "x",
                    s=20,
                    zorder=3,
                )
        if case["p99_ms_mean"] is not None:
            axes["latency"].bar(
                index,
                case["p99_ms_mean"],
                color="#228833",
                hatch=None if case["evidence_complete"] else "//",
            )
        else:
            axes["latency"].text(index, 0, "missing", ha="center", va="bottom")
        labelled = False
        for run in case["runs"]:
            resource = run.get("resources") or {}
            timeline = resource.get("timeline", [])
            if timeline:
                axes["lag"].plot(
                    [row["seconds"] for row in timeline],
                    [row["total_lag"] for row in timeline],
                    label=name if not labelled else None,
                    alpha=0.65,
                    linestyle="-" if run["valid"] else "--",
                )
                labelled = True
    for name in ("goodput", "latency"):
        axes[name].set_xticks(range(len(labels)), labels, rotation=20, ha="right")
        axes[name].grid(axis="y", alpha=0.2)
    axes["goodput"].set_ylabel("Deadline-valid predictions/s")
    axes["goodput"].set_title("Run means and Student-t 95% intervals; points show all runs")
    axes["latency"].set_ylabel("Mean of per-run p99 latency (ms; not pooled p99)")
    slo = _finite(report["study_config"].get("common", {}).get("ttl_ms"))
    if slo is not None:
        axes["latency"].axhline(
            slo, color="#CC3311", linestyle="--", label=f"Declared deadline: {slo:g} ms"
        )
        axes["latency"].legend()
    axes["lag"].set_xlabel("Seconds from measurement start")
    axes["lag"].set_ylabel("Sampled total committed input lag")
    axes["lag"].set_title("Complete in-window samples; each line is one run")
    handles, _ = axes["lag"].get_legend_handles_labels()
    if handles:
        axes["lag"].legend()
    else:
        axes["lag"].text(
            0.5,
            0.5,
            "No complete in-window lag samples",
            transform=axes["lag"].transAxes,
            ha="center",
        )
    for name, figure in figures.items():
        FigureCanvasAgg(figure)
        for extension in ("svg", "png"):
            figure.savefig(output / f"{name}.{extension}", dpi=180)
    return paths
