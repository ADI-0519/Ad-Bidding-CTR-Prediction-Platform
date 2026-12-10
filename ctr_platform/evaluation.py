"""Frozen aligned temporal evaluation; no training, inference or dataset access."""

from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ctr_platform.data import Record
from ctr_platform.training import binary_log_losses, evaluate, validate_predictions

BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 20261206


def _source_identity(record: Record) -> tuple[str, str]:
    fields = record.event_id.split("/")
    if (
        len(fields) != 4
        or fields[0] != "criteo"
        or fields[1] != record.event_time.date().isoformat()
        or not fields[2].endswith(".parquet")
        or "\\" in fields[2]
        or not fields[3].isascii()
        or not fields[3].isdecimal()
        or str(int(fields[3])) != fields[3]
    ):
        raise ValueError("canonical criteo/day/shard.parquet/original_index identity required")
    return fields[1], "/".join(fields[:3])


def evaluate_temporal(
    records: list[Record],
    predictions: dict[str, np.ndarray],
    *,
    baseline: str = "logistic_regression",
) -> dict:
    """Evaluate every selected day/shard with paired conditional cluster intervals.

    The caller must freeze model selection before supplying final labels. A
    deterministic report cannot establish that procedural independence itself.
    """
    if not isinstance(records, list) or not records:
        raise ValueError("a nonempty chronological record list is required")
    if not isinstance(predictions, dict) or not predictions or baseline not in predictions:
        raise ValueError("predictions must include the named baseline")
    if any(not isinstance(name, str) or not name.strip() for name in predictions):
        raise ValueError("prediction model names must be nonblank strings")

    by_day_indices: dict[str, list[int]] = defaultdict(list)
    by_shard_indices: dict[str, list[int]] = defaultdict(list)
    shard_names: list[str] = []
    shard_lookup: dict[str, int] = {}
    shard_codes = np.empty(len(records), dtype=np.intp)
    seen = set()
    previous = None
    for index, record in enumerate(records):
        if not isinstance(record, Record):
            raise ValueError("records must contain Record instances")
        if record.event_id in seen:
            raise ValueError("duplicate source event identity")
        if previous is not None and record.event_time < previous:
            raise ValueError("records must remain chronological and aligned with predictions")
        day, shard = _source_identity(record)
        seen.add(record.event_id)
        previous = record.event_time
        by_day_indices[day].append(index)
        by_shard_indices[shard].append(index)
        if shard not in shard_lookup:
            shard_lookup[shard] = len(shard_names)
            shard_names.append(shard)
        shard_codes[index] = shard_lookup[shard]

    raw_labels = np.asarray([record.label for record in records])
    probabilities = {}
    for name, values in predictions.items():
        labels, probabilities[name] = validate_predictions(raw_labels, values)
    losses = {name: binary_log_losses(labels, values) for name, values in probabilities.items()}
    day_groups = {
        name: np.asarray(indices, dtype=np.intp) for name, indices in sorted(by_day_indices.items())
    }
    shard_groups = {
        name: np.asarray(indices, dtype=np.intp)
        for name, indices in sorted(by_shard_indices.items())
    }
    all_indices = np.arange(len(records), dtype=np.intp)

    def describe(indices: np.ndarray) -> dict:
        metrics = {
            name: evaluate(labels[indices], values[indices])
            for name, values in probabilities.items()
        }
        reference = metrics[baseline]
        support = {
            "count": reference["count"],
            "positive_count": reference["positive_count"],
            "negative_count": reference["count"] - reference["positive_count"],
            "observed_ctr": reference["observed_ctr"],
            "day_count": len({records[int(index)].event_time.date() for index in indices}),
            "shard_count": int(np.unique(shard_codes[indices]).size),
            "min_event_time": records[int(indices[0])]
            .event_time.isoformat()
            .replace("+00:00", "Z"),
            "max_event_time": records[int(indices[-1])]
            .event_time.isoformat()
            .replace("+00:00", "Z"),
        }
        return {"support": support, "metrics": metrics}

    pooled = describe(all_indices)
    days = {name: describe(indices) for name, indices in day_groups.items()}
    shards = {
        name: {"day": name.split("/")[1], **describe(indices)}
        for name, indices in shard_groups.items()
    }
    counts = np.bincount(shard_codes).astype(np.int64)
    draw_cache: dict[tuple[str, ...], np.ndarray] = {}

    def comparison(candidate: str, reference: str) -> dict:
        differences = losses[candidate] - losses[reference]
        totals = np.bincount(shard_codes, weights=differences)

        def slice_difference(indices: np.ndarray) -> dict:
            codes = np.asarray(
                sorted(np.unique(shard_codes[indices]), key=lambda code: shard_names[int(code)]),
                dtype=np.intp,
            )
            keys = tuple(shard_names[int(code)] for code in codes)
            cluster_counts, cluster_sums = counts[codes], totals[codes]
            interval = None
            if len(codes) >= 2:
                if keys not in draw_cache:
                    draw_cache[keys] = np.random.default_rng(BOOTSTRAP_SEED).integers(
                        0, len(codes), size=(BOOTSTRAP_RESAMPLES, len(codes))
                    )
                selected = draw_cache[keys]
                replicates = cluster_sums[selected].sum(axis=1) / cluster_counts[selected].sum(
                    axis=1
                )
                interval = np.quantile(replicates, [0.025, 0.975], method="linear").tolist()
            return {
                "mean_log_loss_difference": float(cluster_sums.sum() / cluster_counts.sum()),
                "count": int(cluster_counts.sum()),
                "cluster_count": len(codes),
                "ci95": interval,
                "interval_status": "conditional_selected_shard_bootstrap"
                if interval is not None
                else "insufficient_clusters",
                "clusters": [
                    {
                        "shard": name,
                        "count": int(count),
                        "mean_log_loss_difference": float(total / count),
                    }
                    for name, count, total in zip(keys, cluster_counts, cluster_sums, strict=True)
                ],
            }

        return {
            "candidate": candidate,
            "reference": reference,
            "direction": "candidate minus reference paired log loss; positive means candidate worse",
            "pooled": slice_difference(all_indices),
            "by_day": {name: slice_difference(indices) for name, indices in day_groups.items()},
            "by_shard": {name: slice_difference(indices) for name, indices in shard_groups.items()},
        }

    return {
        "format_version": 1,
        "baseline": baseline,
        "support": pooled["support"],
        "pooled": pooled["metrics"],
        "by_day": days,
        "by_shard": shards,
        "comparisons": {
            name: comparison(name, baseline) for name in probabilities if name != baseline
        },
        "calibration_comparison": comparison("xgboost", "xgboost_raw")
        if {"xgboost", "xgboost_raw"} <= probabilities.keys()
        else None,
        "uncertainty_protocol": {
            "resamples": BOOTSTRAP_RESAMPLES,
            "seed": BOOTSTRAP_SEED,
            "sampling_unit": "whole observed source shard, paired across models",
            "method": "percentile 2.5/97.5, linear interpolation, NumPy default_rng",
            "weighting": "selected shard loss sums divided by selected row counts; not an IID row bootstrap",
            "scope": "conditional on selected shards and frozen predictions; not population/generalization confidence, temporal drift or training uncertainty",
            "limitations": "Only six planned final shards; day slices have two. Shard independence and representativeness are not established.",
        },
        "evaluation_domain": "selected released-sample day partitions; no within-day timing or population-CTR claim",
    }


def render_evaluation(report: dict, output_dir: Path) -> list[Path]:
    """Explicitly stage and publish one new directory of SVG/PNG figures."""
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(f"evaluation figure directory exists: {output}")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    models = list(report["pooled"])
    colors = ("#4477AA", "#EE6677", "#228833", "#AA3377", "#CCBB44", "#66CCEE")
    reliability = Figure(figsize=(7.5, 7), constrained_layout=True)
    calibration_axis, support_axis = reliability.subplots(
        2, 1, gridspec_kw={"height_ratios": [3, 1]}
    )
    calibration_axis.plot([0, 1], [0, 1], color="grey", linestyle="--", label="Perfect calibration")
    for index, name in enumerate(models):
        bins = report["pooled"][name]["calibration_bins"]
        visible = [item for item in bins if item["count"] > 0]
        color = colors[index % len(colors)]
        x = [item["mean_probability"] for item in visible]
        y = [item["observed_rate"] for item in visible]
        largest = max((item["count"] for item in visible), default=1)
        calibration_axis.plot(x, y, color=color, alpha=0.8, label=name)
        calibration_axis.scatter(
            x, y, color=color, s=[15 + 65 * np.sqrt(item["count"] / largest) for item in visible]
        )
        support_axis.plot(
            [(item["lower"] + item["upper"]) / 2 for item in bins],
            [item["count"] for item in bins],
            marker="o",
            color=color,
            label=name,
        )
    calibration_axis.set(
        xlim=(0, 1),
        ylim=(0, 1),
        ylabel="Observed released-sample click rate",
        title="Pooled held-out reliability; marker size shows bin support",
    )
    calibration_axis.legend(fontsize=8)
    calibration_axis.grid(alpha=0.2)
    support_axis.set(
        xlim=(0, 1), xlabel="Mean predicted probability / fixed bin midpoint", ylabel="Bin count"
    )
    support_axis.grid(alpha=0.2)

    daily = Figure(figsize=(max(7, 2.2 * len(report["by_day"])), 4.8), constrained_layout=True)
    axis = daily.subplots()
    day_names = list(report["by_day"])
    comparisons = list(report["comparisons"])
    width = 0.8 / max(1, len(comparisons))
    for index, name in enumerate(comparisons):
        values = [
            report["comparisons"][name]["by_day"][day]["mean_log_loss_difference"]
            for day in day_names
        ]
        positions = np.arange(len(day_names)) - 0.4 + width * (index + 0.5)
        axis.bar(positions, values, width=width, label=name, color=colors[index % len(colors)])
    axis.axhline(0, color="black", linewidth=0.8)
    axis.set_xticks(
        range(len(day_names)),
        [f"{day}\nn={report['by_day'][day]['support']['count']}" for day in day_names],
    )
    axis.set_ylabel(f"Candidate − {report['baseline']} mean log loss")
    axis.set_title("Held-out source-partition differences; positive is worse")
    axis.grid(axis="y", alpha=0.2)
    if comparisons:
        axis.legend(fontsize=8)
    names = ("reliability", "day-loss-differences")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".evaluation-figures-", dir=output.parent) as temporary:
        staging = Path(temporary) / "figures"
        staging.mkdir()
        for name, figure in zip(names, (reliability, daily), strict=True):
            FigureCanvasAgg(figure)
            for extension in ("svg", "png"):
                figure.savefig(staging / f"{name}.{extension}", dpi=180)
        if output.exists():
            raise FileExistsError(f"evaluation figure directory exists: {output}")
        staging.rename(output)
    return [output / f"{name}.{extension}" for name in names for extension in ("svg", "png")]
