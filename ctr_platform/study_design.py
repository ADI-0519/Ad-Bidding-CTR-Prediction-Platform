"""Pure contrast resolution shared by study preflight and analysis."""

import re

SAFE_STUDY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
_CONTRAST_FIELDS = {"contrast_id", "baseline_case", "treatment_case"}


def resolve_contrasts(config: dict, case_ids: list[str]) -> dict[str, tuple[str, str]]:
    """Resolve named baseline/treatment endpoints without changing the input plan.

    Omission retains the historical treatment-case labels. An explicit malformed
    declaration never falls back to that legacy behaviour.
    """
    baseline = config.get("baseline_case")
    if "contrasts" not in config:
        if baseline is None:
            return {}
        if not isinstance(baseline, str) or baseline not in case_ids:
            raise ValueError("baseline_case must name a declared case")
        return {name: (baseline, name) for name in case_ids if name != baseline}
    if baseline is not None:
        raise ValueError("declare contrasts or baseline_case, not both")
    entries = config["contrasts"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 32:
        raise ValueError("contrasts must be a list of 1-32 named comparisons")
    result = {}
    pairs = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != _CONTRAST_FIELDS:
            raise ValueError("contrast has missing or unknown fields")
        name, left, right = (
            entry[field] for field in ("contrast_id", "baseline_case", "treatment_case")
        )
        if not isinstance(name, str) or SAFE_STUDY_ID.fullmatch(name) is None or name in result:
            raise ValueError("contrast IDs must be unique safe names")
        if (
            not isinstance(left, str)
            or not isinstance(right, str)
            or left not in case_ids
            or right not in case_ids
            or left == right
        ):
            raise ValueError("contrast endpoints must name distinct declared cases")
        if (left, right) in pairs:
            raise ValueError("duplicate contrast endpoint pair")
        pairs.add((left, right))
        result[name] = (left, right)
    return result
