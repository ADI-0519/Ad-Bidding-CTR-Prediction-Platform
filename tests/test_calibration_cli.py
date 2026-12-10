"""CLI delegates stage gates; acquisition must remain inside the stage callback."""

import contextlib
import io
import json
from pathlib import Path
from unittest.mock import patch

from ctr_platform.cli import main


def test_fit_cli_forwards_only_declared_fitting_inputs():
    with (
        patch("ctr_platform.calibration_study.fit_calibration_study") as fit,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        status = main(
            [
                "calibration-fit",
                "--protocol",
                "p.json",
                "--data",
                "fit.jsonl",
                "--historical",
                "old.jsonl",
                "--bundle",
                "base",
                "--output",
                "out",
            ]
        )
    assert status == 0
    fit.assert_called_once_with(
        Path("p.json"), Path("fit.jsonl"), Path("old.jsonl"), Path("base"), Path("out")
    )


def test_confirmation_cli_does_not_acquire_before_controller_gate(tmp_path):
    protocol = tmp_path / "protocol.json"
    protocol.write_text(
        json.dumps(
            {"role_manifests": {"confirmation": {"path": "final.json"}}, "max_source_bytes": 1000}
        )
    )
    with (
        patch("ctr_platform.calibration_study.confirm_calibration_study") as stage,
        patch("ctr_platform.sampling.sample_manifest") as acquire,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        assert (
            main(
                [
                    "calibration-confirm",
                    "--protocol",
                    str(protocol),
                    "--fitted",
                    "fit",
                    "--selection",
                    "selected",
                    "--output",
                    "final",
                ]
            )
            == 0
        )
        acquire.assert_not_called()
        callback = stage.call_args.kwargs["acquire_data"]
        assert callable(callback)
        callback()
        acquire.assert_called_once_with(
            tmp_path / "final.json", Path("final/source"), max_source_bytes=1000
        )


def test_existing_confirmation_path_still_goes_through_controller():
    with (
        patch("ctr_platform.calibration_study.confirm_calibration_study") as stage,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        assert (
            main(
                [
                    "calibration-confirm",
                    "--protocol",
                    "p.json",
                    "--fitted",
                    "fit",
                    "--selection",
                    "selected",
                    "--data",
                    "heldout.jsonl",
                    "--output",
                    "out",
                ]
            )
            == 0
        )
    stage.assert_called_once_with(
        Path("p.json"),
        Path("heldout.jsonl"),
        Path("fit"),
        Path("selected"),
        Path("out"),
        acquire_data=None,
    )


def test_failed_gate_prevents_acquisition(tmp_path):
    protocol = tmp_path / "p.json"
    protocol.write_text(
        json.dumps(
            {"role_manifests": {"selection": {"path": "select.json"}}, "max_source_bytes": 1000}
        )
    )
    with (
        patch(
            "ctr_platform.calibration_study.select_calibration_study",
            side_effect=ValueError("seal changed"),
        ),
        patch("ctr_platform.sampling.sample_manifest") as acquire,
        contextlib.redirect_stderr(io.StringIO()),
    ):
        assert (
            main(
                [
                    "calibration-select",
                    "--protocol",
                    str(protocol),
                    "--fitted",
                    "fit",
                    "--output",
                    "out",
                ]
            )
            == 2
        )
        acquire.assert_not_called()
