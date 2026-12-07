"""Pure provenance validation: no host queries or fabricated native limits."""

import copy
import unittest

from ctr_platform.environment_ledger import (
    parse_cpu_ids,
    validate_broker_environment,
    validate_native_actual,
    validate_native_declared,
)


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


class CpuListTests(unittest.TestCase):
    def test_existing_cpulist_normalization_and_boundaries_are_preserved(self):
        self.assertEqual([0, 1, 2, 4, 6, 7], parse_cpu_ids("0-2,4,6-7\n"))
        self.assertEqual([0, 2], parse_cpu_ids(" 00,02 "))
        self.assertEqual([65535], parse_cpu_ids("65535"))
        self.assertEqual(4096, len(parse_cpu_ids("0-4095")))

    def test_malformed_repeated_or_unbounded_cpulists_fail(self):
        for value in (
            None,
            True,
            [],
            "",
            " ",
            "1, 2",
            "-1",
            "2-1",
            "0,0",
            "0-2,2",
            "65536",
            "0-4096",
            "0,",
            "0" * 65537,
        ):
            with self.subTest(value=repr(value)[:60]), self.assertRaises(ValueError):
                parse_cpu_ids(value)


class BrokerLedgerTests(unittest.TestCase):
    def test_format_one_preserves_cgroup_grammar_without_native_binding(self):
        evidence = ledger(1)
        original = copy.deepcopy(evidence)
        self.assertIsNone(validate_broker_environment(evidence, "127.0.0.1:9094"))
        for role in ("broker", "runner"):
            evidence["resources"][role].update(cpu_max=" max 100000\n", memory_max="max")
        validate_broker_environment(evidence, "127.0.0.1:9094")
        # Neither legacy evidence nor an absent optional capture invents binding.
        validate_native_declared(original, {}, None, None)
        validate_native_actual(original, None, None, observer_actual="not queried")
        validate_native_declared(None, {}, None, None)
        validate_native_actual(None, None, None)
        self.assertEqual("0,2", original["resources"]["runner"]["cpuset_cpus"])

    def test_format_two_preserves_unknown_native_limits_and_original_capture(self):
        evidence = ledger()
        original = copy.deepcopy(evidence)
        validate_broker_environment(evidence, "127.0.0.1:9094")
        self.assertEqual(original, evidence)
        runner = evidence["resources"]["runner"]
        self.assertIsNone(runner["cpu_max"])
        self.assertIsNone(runner["memory_max"])

    def test_common_header_cannot_be_replaced_with_unpinned_or_wrong_endpoint_data(self):
        changes = (
            ("format_version", True),
            ("format_version", 1.0),
            ("format_version", 3),
            ("bootstrap_servers", "kafka:19092"),
            ("image_digest", "sha256:abc"),
            ("image_digest", "sha256:" + "A" * 64),
            ("image_digest", True),
            ("compose_configuration", {}),
            ("compose_configuration", []),
            ("resources", None),
            ("resources", []),
        )
        for field, value in changes:
            evidence = ledger()
            evidence[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_broker_environment(evidence, "127.0.0.1:9094")
        for value in (None, [], True):
            with self.subTest(evidence=value), self.assertRaises(ValueError):
                validate_broker_environment(value, "127.0.0.1:9094")

    def test_format_one_and_two_broker_both_reject_fake_cgroup_readouts(self):
        changes = (
            ("cpuset_cpus", []),
            ("cpuset_cpus", "0,0"),
            ("cpu_max", 200000),
            ("cpu_max", "0 100000"),
            ("cpu_max", "200000 0"),
            ("cpu_max", "1.5 100000"),
            ("memory_max", None),
            ("memory_max", True),
            ("memory_max", "0"),
        )
        for version, role in ((1, "broker"), (1, "runner"), (2, "broker")):
            for field, value in changes:
                evidence = ledger(version)
                evidence["resources"][role][field] = value
                with (
                    self.subTest(version=version, role=role, field=field),
                    self.assertRaises(ValueError),
                ):
                    validate_broker_environment(evidence, "127.0.0.1:9094")

    def test_format_two_requires_both_correct_resource_variants(self):
        for role, value in (
            ("broker", "native_host_affinity"),
            ("runner", "cgroup_v2"),
            ("runner", None),
        ):
            evidence = ledger()
            evidence["resources"][role]["kind"] = value
            with self.subTest(role=role, value=value), self.assertRaises(ValueError):
                validate_broker_environment(evidence, "127.0.0.1:9094")

    def test_native_unknown_limits_must_be_explicit_not_fabricated_or_unlimited(self):
        for field, value in (
            ("cpu_max", "max 100000"),
            ("cpu_max", "400000 100000"),
            ("memory_max", "max"),
            ("memory_max", 16_000_000_000),
            ("limits_status", "unlimited"),
            ("limits_status", None),
        ):
            evidence = ledger()
            evidence["resources"]["runner"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_broker_environment(evidence, "127.0.0.1:9094")
        for field in ("cpu_max", "memory_max", "limits_status"):
            evidence = ledger()
            del evidence["resources"]["runner"][field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                validate_broker_environment(evidence, "127.0.0.1:9094")

    def test_native_host_requires_observed_fields_with_strict_numeric_types(self):
        changes = (
            ("platform", ""),
            ("platform", None),
            ("processor", True),
            ("logical_cpus", True),
            ("logical_cpus", 8.0),
            ("logical_cpus", 0),
            ("physical_cpus_reported", True),
            ("physical_cpus_reported", 0),
            ("physical_cpus_reported", 9),
            ("ram_bytes", True),
            ("ram_bytes", 0),
        )
        for field, value in changes:
            evidence = ledger()
            evidence["resources"]["runner"]["host"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_broker_environment(evidence, "127.0.0.1:9094")
        for field in ledger()["resources"]["runner"]["host"]:
            evidence = ledger()
            del evidence["resources"]["runner"]["host"][field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                validate_broker_environment(evidence, "127.0.0.1:9094")
        evidence = ledger()
        evidence["resources"]["runner"]["host"]["physical_cpus_reported"] = None
        validate_broker_environment(evidence, "127.0.0.1:9094")

    def test_native_masks_are_bounded_int_lists_inside_observed_host_range(self):
        for field in ("source_cpu_ids", "worker_cpu_ids"):
            for value in (
                None,
                "0,2",
                [],
                [True],
                [-1],
                [0, 0],
                [0.0],
                [8],
                [65536],
                list(range(4097)),
            ):
                evidence = ledger()
                evidence["resources"]["runner"][field] = value
                with (
                    self.subTest(field=field, value=repr(value)[:50]),
                    self.assertRaises(ValueError),
                ):
                    validate_broker_environment(evidence, "127.0.0.1:9094")


class NativeBindingTests(unittest.TestCase):
    def test_runtime_and_requested_masks_bind_without_queries_or_mutation(self):
        evidence = ledger()
        original = copy.deepcopy(evidence)
        runtime = {**evidence["resources"]["runner"]["host"], "python": "separate metadata"}
        validate_native_declared(evidence, runtime, [2, 0], [6, 4])
        validate_native_actual(evidence, [2, 0], [[4, 6]] * 12, observer_actual=[0, 2])
        self.assertEqual(original, evidence)

    def test_every_observed_runtime_host_field_must_match_exactly(self):
        evidence = ledger()
        expected = evidence["resources"]["runner"]["host"]
        for field, value in (
            ("platform", "different"),
            ("processor", "different"),
            ("logical_cpus", 16),
            ("physical_cpus_reported", None),
            ("ram_bytes", 32_000_000_000),
            ("ram_bytes", True),
        ):
            runtime = {**expected, field: value}
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_native_declared(evidence, runtime, [0, 2], [4, 6])
        for field in expected:
            runtime = dict(expected)
            del runtime[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                validate_native_declared(evidence, runtime, [0, 2], [4, 6])
        evidence["resources"]["runner"]["host"]["physical_cpus_reported"] = None
        validate_native_declared(evidence, {**expected}, [0, 2], [4, 6])

    def test_declared_source_and_shared_worker_masks_must_match_ledger(self):
        evidence = ledger()
        runtime = evidence["resources"]["runner"]["host"]
        for source, worker in (
            (None, [4, 6]),
            ([0], [4, 6]),
            ([0, 2], None),
            ([0, 2], [4]),
            ([0, 2], [True, 6]),
            ([0, 2, 2], [4, 6]),
        ):
            with self.subTest(source=source, worker=worker), self.assertRaises(ValueError):
                validate_native_declared(evidence, runtime, source, worker)

    def test_actual_masks_require_all_workers_not_just_first_or_union(self):
        evidence = ledger()
        for source, workers, observer in (
            ([0], [[4, 6]], None),
            ([0, 2], [[4, 6], [4]], None),
            ([0, 2], [[4], [6]], None),
            ([0, 2], [], None),
            ([0, 2], [[4, 6]] * 13, None),
            ([0, 2], [[4, 6]], [0]),
            ([0, 2], [[4, 6]], [True, 2]),
        ):
            with (
                self.subTest(source=source, workers=workers, observer=observer),
                self.assertRaises(ValueError),
            ):
                validate_native_actual(evidence, source, workers, observer_actual=observer)

    def test_cpu_number_overlap_does_not_claim_host_guest_or_worker_exclusivity(self):
        evidence = ledger()
        # Broker guest IDs already overlap native source IDs; these are different namespaces.
        evidence["resources"]["runner"]["worker_cpu_ids"] = [0, 2]
        runtime = evidence["resources"]["runner"]["host"]
        validate_broker_environment(evidence, "127.0.0.1:9094")
        validate_native_declared(evidence, runtime, [0, 2], [0, 2])
        validate_native_actual(evidence, [0, 2], [[0, 2]] * 4, observer_actual=[0, 2])


if __name__ == "__main__":
    unittest.main()
