"""Frontier CLI uses the shared staged acquisition path, not another executor."""

import contextlib
import io
import json
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

from ctr_platform.cli import main


def controller_stub():
    module = ModuleType("ctr_platform.model_frontier")
    module.fit_frontier, module.confirm_frontier = Mock(), Mock()
    return module


def test_fit_frontier_cli_forwards_declared_prepared_parent_inputs():
    module = controller_stub()
    with (
        patch.dict(sys.modules, {module.__name__: module}),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        assert (
            main(
                [
                    "frontier-fit",
                    "--protocol",
                    "p.json",
                    "--prepared",
                    "prepared",
                    "--bundle",
                    "parent",
                    "--output",
                    "fit",
                ]
            )
            == 0
        )
    module.fit_frontier.assert_called_once_with(
        Path("p.json"), Path("prepared"), Path("parent"), Path("fit")
    )


def test_frontier_confirmation_acquisition_waits_for_controller(tmp_path):
    protocol = tmp_path / "p.json"
    protocol.write_text(
        json.dumps(
            {"role_manifests": {"confirmation": {"path": "fresh.json"}}, "max_source_bytes": 1000}
        )
    )
    module = controller_stub()
    with (
        patch.dict(sys.modules, {module.__name__: module}),
        patch("ctr_platform.sampling.sample_manifest") as acquire,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        assert (
            main(
                [
                    "frontier-confirm",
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
        callback = module.confirm_frontier.call_args.kwargs["acquire_data"]
        callback()
        acquire.assert_called_once_with(
            tmp_path / "fresh.json", Path("final/source"), max_source_bytes=1000
        )


def test_frontier_confirmation_rejection_does_not_acquire(tmp_path):
    protocol = tmp_path / "p.json"
    protocol.write_text(
        json.dumps(
            {"role_manifests": {"confirmation": {"path": "fresh.json"}}, "max_source_bytes": 1000}
        )
    )
    module = controller_stub()
    module.confirm_frontier.side_effect = ValueError("consumed or invalid prior seal")
    with (
        patch.dict(sys.modules, {module.__name__: module}),
        patch("ctr_platform.sampling.sample_manifest") as acquire,
        contextlib.redirect_stderr(io.StringIO()),
    ):
        assert (
            main(
                [
                    "frontier-confirm",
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
