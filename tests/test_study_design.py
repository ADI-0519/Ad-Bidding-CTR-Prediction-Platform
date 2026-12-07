"""Contrast declarations are shared by execution and retrospective analysis."""

import unittest

from ctr_platform.study_design import resolve_contrasts


class ContrastDesignTests(unittest.TestCase):
    cases = ["small", "scalar", "vector", "parallel"]

    def test_omission_preserves_legacy_baseline_and_labels(self):
        self.assertEqual(resolve_contrasts({}, self.cases), {})
        self.assertEqual(resolve_contrasts({"baseline_case": None}, self.cases), {})
        self.assertEqual(
            resolve_contrasts({"baseline_case": "scalar"}, self.cases),
            {
                "small": ("scalar", "small"),
                "vector": ("scalar", "vector"),
                "parallel": ("scalar", "parallel"),
            },
        )
        with self.assertRaises(ValueError):
            resolve_contrasts({"baseline_case": "absent"}, self.cases)

    def test_explicit_adjacent_contrasts_preserve_direction_and_input(self):
        entries = [
            {"contrast_id": name, "baseline_case": left, "treatment_case": right}
            for name, left, right in (
                ("batching", "small", "scalar"),
                ("vectorization", "scalar", "vector"),
                ("parallelism", "vector", "parallel"),
            )
        ]
        configuration = {"baseline_case": None, "contrasts": entries}
        self.assertEqual(
            resolve_contrasts(configuration, self.cases),
            {
                "batching": ("small", "scalar"),
                "vectorization": ("scalar", "vector"),
                "parallelism": ("vector", "parallel"),
            },
        )
        self.assertIs(configuration["contrasts"], entries)
        self.assertEqual(entries[0]["baseline_case"], "small")

    def test_present_invalid_list_cannot_silently_use_legacy_fallback(self):
        for value in (None, [], {}, "batching", True, [None], ["scalar"]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                resolve_contrasts({"contrasts": value}, self.cases)

    def test_invalid_fields_names_endpoints_and_duplicates_are_rejected(self):
        entry = {
            "contrast_id": "vectorization",
            "baseline_case": "scalar",
            "treatment_case": "vector",
        }
        bad_entries = [
            {key: value for key, value in entry.items() if key != "contrast_id"},
            {**entry, "extra": 1},
            *({**entry, "contrast_id": value} for value in ("", "../gain", "a" * 41, 1, True)),
            *({**entry, "baseline_case": value} for value in (None, True, [], "unknown")),
            *({**entry, "treatment_case": value} for value in (None, {}, "unknown", "scalar")),
        ]
        for candidate in bad_entries:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                resolve_contrasts({"contrasts": [candidate]}, self.cases)
        for duplicate in (
            entry,
            {**entry, "contrast_id": "same-pair"},
            {**entry, "baseline_case": "small"},
        ):
            with self.subTest(duplicate=duplicate), self.assertRaises(ValueError):
                resolve_contrasts({"contrasts": [entry, duplicate]}, self.cases)
        with self.assertRaises(ValueError):
            resolve_contrasts({"baseline_case": "small", "contrasts": [entry]}, self.cases)

    def test_explicit_count_is_bounded_without_restricting_legitimate_reverse_pairs(self):
        cases = [f"case-{index}" for index in range(9)]
        entries = [
            {"contrast_id": f"c-{left}-{right}", "baseline_case": left, "treatment_case": right}
            for left in cases
            for right in cases
            if left != right
        ]
        self.assertEqual(len(resolve_contrasts({"contrasts": entries[:32]}, cases)), 32)
        with self.assertRaises(ValueError):
            resolve_contrasts({"contrasts": entries[:33]}, cases)
