"""HTTP health endpoint for Render, served by the standard library in a thread.

The probe runs on the bot's event loop through ``run_coroutine_threadsafe`` so the
database check uses the same engine and connection pool as the bot itself.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Awaitable, Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

logger = logging.getLogger(__name__)


class HealthServer:
    def __init__(self, port: int, loop: asyncio.AbstractEventLoop, probe: Callable[[], Awaitable[dict[str, Any]]]) -> None:
        self._port = port
        self._loop = loop
        self._probe = probe
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        probe = self._probe
        loop = self._loop

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - stdlib naming
                if self.path not in ("/", "/healthz"):
                    self._send(404, {"status": "not_found"})
                    return
                try:
                    payload = asyncio.run_coroutine_threadsafe(probe(), loop).result(timeout=3)
                except Exception as exc:  # loop stopped, db gone, timeout
                    logger.warning("health probe failed: %s", exc)
                    self._send(503, {"status": "degraded", "db": False})
                    return
                self._send(200 if payload.get("status") == "ok" else 503, payload)

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt: str, *args: Any) -> None:
                logger.debug("health: " + fmt, *args)

        try:
            self._server = ThreadingHTTPServer(("0.0.0.0", self._port), Handler)
        except OSError as exc:
            logger.warning("health endpoint disabled, port %s unavailable: %s", self._port, exc)
            return

        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, name="health", daemon=True)
        self._thread.start()
        logger.info("health endpoint listening on :%s", self._port)

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
