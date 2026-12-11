"""Frontier CLI uses the shared staged acquisition path, not another executor."""

import contextlib
import io
import json
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

import pytest

from ctr_platform.cli import main


def controller_stub(kind):
    names = {
        "frontier": ("model_frontier", "fit_frontier", "confirm_frontier"),
        "budget": ("budget_study", "fit_budget_study", "confirm_budget_study"),
    }
    module_name, fit_name, confirm_name = names[kind]
    module = ModuleType(f"ctr_platform.{module_name}")
    fit, confirm = Mock(), Mock()
    setattr(module, fit_name, fit)
    setattr(module, confirm_name, confirm)
    return module, fit, confirm


@pytest.mark.parametrize("kind", ["frontier", "budget"])
def test_fit_cli_forwards_declared_prepared_reference_inputs(kind):
    module, fit, _ = controller_stub(kind)
    with (
        patch.dict(sys.modules, {module.__name__: module}),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        assert (
            main(
                [
                    f"{kind}-fit",
                    "--protocol",
                    "p.json",
                    "--prepared",
                    "prepared",
                    "--bundle",
                    "parent",
                    *(["--linear-bundle", "linear"] if kind == "budget" else []),
                    "--output",
                    "fit",
                ]
            )
            == 0
        )
    inputs = [Path("p.json"), Path("prepared"), Path("parent")]
    if kind == "budget":
        inputs.append(Path("linear"))
    fit.assert_called_once_with(*inputs, Path("fit"))


@pytest.mark.parametrize("kind", ["frontier", "budget"])
def test_confirmation_acquisition_waits_for_controller(tmp_path, kind):
    protocol = tmp_path / "p.json"
    protocol.write_text(
        json.dumps(
            {"role_manifests": {"confirmation": {"path": "fresh.json"}}, "max_source_bytes": 1000}
        )
    )
    module, _, confirm = controller_stub(kind)
    with (
        patch.dict(sys.modules, {module.__name__: module}),
        patch("ctr_platform.sampling.sample_manifest") as acquire,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        assert (
            main(
                [
                    f"{kind}-confirm",
                    "--protocol",
                    str(protocol),
                    "--fitted",
                    "fit",
                    "--output",
                    "final",
                ]
            )
            == 0
        )
        acquire.assert_not_called()
        callback = confirm.call_args.kwargs["acquire_data"]
        callback()
        acquire.assert_called_once_with(
            tmp_path / "fresh.json", Path("final/source"), max_source_bytes=1000
        )


@pytest.mark.parametrize("kind", ["frontier", "budget"])
def test_confirmation_rejection_does_not_acquire(tmp_path, kind):
    protocol = tmp_path / "p.json"
    protocol.write_text(
        json.dumps(
            {"role_manifests": {"confirmation": {"path": "fresh.json"}}, "max_source_bytes": 1000}
        )
    )
    module, _, confirm = controller_stub(kind)
    confirm.side_effect = ValueError("consumed or invalid prior seal")
    with (
        patch.dict(sys.modules, {module.__name__: module}),
        patch("ctr_platform.sampling.sample_manifest") as acquire,
        contextlib.redirect_stderr(io.StringIO()),
    ):
        assert (
            main(
                [
                    f"{kind}-confirm",
                    "--protocol",
                    str(protocol),
                    "--fitted",
                    "fit",
                    "--output",
                    "final",
                ]
            )
            == 2
        )
        acquire.assert_not_called()
