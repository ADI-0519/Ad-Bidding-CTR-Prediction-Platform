"""Pure schema and observation binding for captured broker/runner evidence.

This validates supplied observations, not host identity authenticity, exclusivity
or unobserved resource limits. It performs no file, process or kernel queries.
"""

import re


def parse_cpu_ids(value: str) -> list[int]:
    """Bounded Linux cpulist grammar, also used for captured cgroup evidence."""
    if not isinstance(value, str) or not value.strip() or len(value) > 65536:
        raise ValueError("CPU set must be bounded nonblank cpulist text")
    result = set()
    for part in value.strip().split(","):
        match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", part)
        if match is None:
            raise ValueError("invalid CPU set syntax")
        start, end = int(match[1]), int(match[2] or match[1])
        if not 0 <= start <= end <= 65535 or end - start >= 4096:
            raise ValueError("CPU set exceeds its explicit bound")
        values = set(range(start, end + 1))
        if result & values or len(result | values) > 4096:
            raise ValueError("CPU set contains repeats or too many IDs")
        result.update(values)
    return sorted(result)


def _version(evidence: object) -> int:
    if not isinstance(evidence, dict):
        raise ValueError("broker environment evidence must be an object")
    version = evidence.get("format_version")
    if type(version) is not int or version not in (1, 2):
        raise ValueError("unsupported broker environment evidence version")
    return version


def _resources(evidence: dict) -> dict:
    resources = evidence.get("resources")
    if not isinstance(resources, dict):
        raise ValueError("broker/runner resource evidence is required")
    for role in ("broker", "runner"):
        if not isinstance(resources.get(role), dict):
            raise ValueError(f"{role} resource evidence must be an object")
    return resources


def _validate_cgroup(values: dict, role: str) -> None:
    parse_cpu_ids(values.get("cpuset_cpus"))
    cpu, memory = values.get("cpu_max"), values.get("memory_max")
    if (
        not isinstance(cpu, str)
        or re.fullmatch(r"(?:max|[1-9][0-9]*)\s+[1-9][0-9]*", cpu.strip()) is None
    ):
        raise ValueError(f"invalid captured {role} cpu_max")
    if not isinstance(memory, str) or re.fullmatch(r"max|[1-9][0-9]*", memory.strip()) is None:
        raise ValueError(f"invalid captured {role} memory_max")


_HOST_FIELDS = ("platform", "processor", "logical_cpus", "physical_cpus_reported", "ram_bytes")


def _validate_host(host: object) -> dict:
    if not isinstance(host, dict) or any(field not in host for field in _HOST_FIELDS):
        raise ValueError("native host must retain all observed runtime fields")
    if not isinstance(host["platform"], str) or not host["platform"].strip():
        raise ValueError("native host platform must be observed nonblank text")
    if not isinstance(host["processor"], str):
        raise ValueError(
            "native host processor must retain observed text, including unknown empty text"
        )
    logical, physical, ram = (
        host["logical_cpus"],
        host["physical_cpus_reported"],
        host["ram_bytes"],
    )
    if type(logical) is not int or logical < 1:
        raise ValueError("native host logical_cpus must be a positive integer")
    if physical is not None and (type(physical) is not int or not 1 <= physical <= logical):
        raise ValueError(
            "native host physical_cpus_reported must be unknown or a valid observed count"
        )
    if type(ram) is not int or ram < 1:
        raise ValueError("native host ram_bytes must be a positive integer")
    return host


def _mask(value: object, logical: int, name: str) -> set[int]:
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= 4096
        or any(type(item) is not int or not 0 <= item <= 65535 or item >= logical for item in value)
        or len(set(value)) != len(value)
    ):
        raise ValueError(f"{name} requires distinct bounded integer host CPU IDs")
    return set(value)


def _native_runner(evidence: object) -> dict | None:
    if evidence is None or _version(evidence) == 1:
        return None
    runner = _resources(evidence)["runner"]
    if runner.get("kind") != "native_host_affinity":
        raise ValueError("format-2 runner must use native_host_affinity evidence")
    if any(field not in runner or runner[field] is not None for field in ("cpu_max", "memory_max")):
        raise ValueError(
            "native runner quota and memory limits must be explicitly unknown null values"
        )
    if runner.get("limits_status") != "unverified":
        raise ValueError("native runner limits_status must remain unverified")
    host = _validate_host(runner.get("host"))
    for field in ("source_cpu_ids", "worker_cpu_ids"):
        _mask(runner.get(field), host["logical_cpus"], field)
    return runner


def validate_broker_environment(evidence: object, bootstrap: str) -> None:
    """Validate format 1 unchanged, or tagged cgroup-broker/native-runner format 2."""
    version = _version(evidence)
    if evidence.get("bootstrap_servers") != bootstrap:
        raise ValueError("broker evidence bootstrap differs from the requested endpoint")
    digest = evidence.get("image_digest")
    if (
        not isinstance(digest, str)
        or re.fullmatch(r"(?:[^@\s]+@)?sha256:[0-9a-f]{64}", digest) is None
    ):
        raise ValueError("broker image digest must pin actual SHA256 bytes")
    if (
        not isinstance(evidence.get("compose_configuration"), dict)
        or not evidence["compose_configuration"]
    ):
        raise ValueError("actual resolved Compose configuration is required")
    resources = _resources(evidence)
    if version == 1:
        for role in ("broker", "runner"):
            _validate_cgroup(resources[role], role)
    else:
        if resources["broker"].get("kind") != "cgroup_v2":
            raise ValueError("format-2 broker must use cgroup_v2 evidence")
        _validate_cgroup(resources["broker"], "broker")
        _native_runner(evidence)


def validate_native_declared(
    evidence: object, runtime: object, source_mask: object, worker_mask: object
) -> None:
    """Bind native host observations and requested masks before run side effects.

    Format 1 and absent optional evidence retain their historical unbound meaning.
    The caller still owns its existing available-affinity guard.
    """
    runner = _native_runner(evidence)
    if runner is None:
        return
    observed = _validate_host(runtime)
    host = runner["host"]
    if any(
        type(observed[field]) is not type(host[field]) or observed[field] != host[field]
        for field in _HOST_FIELDS
    ):
        raise ValueError("native ledger host differs from the actual runtime")
    for actual, field in ((source_mask, "source_cpu_ids"), (worker_mask, "worker_cpu_ids")):
        if _mask(actual, host["logical_cpus"], field) != set(runner[field]):
            raise ValueError(f"requested {field} differs from the native ledger")


def validate_native_actual(
    evidence: object, source_actual: object, worker_masks: object, observer_actual: object = None
) -> None:
    """Bind existing verified readiness observations; never query processes here.

    All workers share one declared allowance. Host and guest CPU numbers are not
    combined or compared to infer physical placement or exclusive reservations.
    """
    runner = _native_runner(evidence)
    if runner is None:
        return
    logical = runner["host"]["logical_cpus"]
    expected_source, expected_worker = set(runner["source_cpu_ids"]), set(runner["worker_cpu_ids"])
    if _mask(source_actual, logical, "actual source affinity") != expected_source:
        raise ValueError("actual source affinity differs from the native ledger")
    if not isinstance(worker_masks, list) or not 1 <= len(worker_masks) <= 12:
        raise ValueError("native ledger binding requires every actual worker mask")
    for mask in worker_masks:
        if _mask(mask, logical, "actual worker affinity") != expected_worker:
            raise ValueError("actual worker affinity differs from the shared native ledger mask")
    if (
        observer_actual is not None
        and _mask(observer_actual, logical, "actual observer affinity") != expected_source
    ):
        raise ValueError("actual observer affinity differs from the native source allowance")
