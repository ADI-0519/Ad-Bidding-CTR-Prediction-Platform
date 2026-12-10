"""CLI drain budget and installed-Uvicorn cancellation, not load evidence."""

import asyncio
import contextlib
import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import uvicorn

from ctr_platform.cli import main


class ServingShutdownCliTests(unittest.TestCase):
    def test_default_and_explicit_budget_preserve_service_configuration(self):
        for override, expected in (([], 5), (["--graceful-shutdown-seconds", "3"], 3)):
            with (
                self.subTest(override=override),
                patch("ctr_platform.api.create_app", return_value=object()) as create,
                patch("uvicorn.run") as serve,
            ):
                code = main(
                    [
                        "serve",
                        "--bundle",
                        "frozen-bundle",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "18080",
                        "--max-in-flight",
                        "2",
                        "--timeout-ms",
                        "100",
                        "--no-access-log",
                        *override,
                    ]
                )
                self.assertEqual(code, 0)
                create.assert_called_once_with(
                    Path("frozen-bundle"), max_in_flight=2, timeout_ms=100.0
                )
                serve.assert_called_once_with(
                    create.return_value,
                    host="127.0.0.1",
                    port=18080,
                    access_log=False,
                    timeout_graceful_shutdown=expected,
                )

    def test_invalid_budget_never_initializes_application_or_server(self):
        for value in ("0", "-1", "nan", "inf", "-inf", "1.5", "true"):
            with (
                self.subTest(value=value),
                patch("ctr_platform.api.create_app") as create,
                patch("uvicorn.run") as serve,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                try:
                    code = main(
                        [
                            "serve",
                            "--bundle",
                            "unused",
                            f"--graceful-shutdown-seconds={value}",
                        ]
                    )
                except SystemExit as error:
                    code = error.code
                self.assertEqual(code, 2)
                create.assert_not_called()
                serve.assert_not_called()


class _UnclosedListener:
    def __init__(self):
        self.closed = False
        self.wait_started = False

    def close(self):
        self.closed = True

    async def wait_closed(self):
        self.wait_started = True
        await asyncio.Event().wait()


class UvicornDrainTests(unittest.IsolatedAsyncioTestCase):
    def server(self):
        config = uvicorn.Config(
            "unused:app", timeout_graceful_shutdown=1, log_config=None, lifespan="off"
        )
        server = uvicorn.Server(config)
        server.lifespan = SimpleNamespace(shutdown=AsyncMock())
        return server

    async def test_unclosed_listener_wait_is_timed_out_before_lifespan(self):
        server = self.server()
        listener = _UnclosedListener()
        server.servers = [listener]
        with self.assertLogs("uvicorn.error", level="ERROR") as messages:
            await asyncio.wait_for(server.shutdown(), timeout=5)
        self.assertTrue(listener.closed)
        self.assertTrue(listener.wait_started)
        self.assertIn("timeout graceful shutdown exceeded", messages.output[0])
        server.lifespan.shutdown.assert_awaited_once_with()

    async def test_unfinished_asgi_task_is_cancelled_and_lifespan_still_runs(self):
        server = self.server()
        server.servers = []
        task = asyncio.create_task(asyncio.Event().wait())
        server.server_state.tasks.add(task)
        try:
            with self.assertLogs("uvicorn.error", level="ERROR"):
                await asyncio.wait_for(server.shutdown(), timeout=5)
            with self.assertRaises(asyncio.CancelledError):
                await task
            server.lifespan.shutdown.assert_awaited_once_with()
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
