"""The only HTTP entry point: platform health and the Telegram webhook.

Telegram posts updates here (through the Cloudflare Worker). The handler checks the
secret token Telegram sends, then puts the update on the application queue — the same
queue the polling updater would otherwise fill.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Awaitable, Callable
from typing import Any

from aiohttp import web
from telegram import Update
from telegram.ext import Application

logger = logging.getLogger(__name__)

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


class HttpServer:
    def __init__(
        self,
        *,
        port: int,
        application: Application,
        probe: Callable[[], Awaitable[dict[str, Any]]],
        webhook_path: str | None = None,
        webhook_secret: str | None = None,
    ) -> None:
        self._port = port
        self._application = application
        self._probe = probe
        self._webhook_path = webhook_path
        self._webhook_secret = webhook_secret
        self._runner: web.AppRunner | None = None

    def build(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self._health)
        app.router.add_get("/healthz", self._health)
        if self._webhook_path and self._webhook_secret:
            app.router.add_post(self._webhook_path, self._webhook)
        return app

    async def _health(self, request: web.Request) -> web.Response:
        payload = await self._probe()
        return web.json_response(payload, status=200 if payload.get("status") == "ok" else 503)

    async def _webhook(self, request: web.Request) -> web.Response:
        provided = request.headers.get(SECRET_HEADER, "")
        if not secrets.compare_digest(provided, self._webhook_secret or ""):
            logger.warning("rejected a webhook call with a wrong secret")
            return web.json_response({"status": "forbidden"}, status=403)
        try:
            payload = await request.json()
        except ValueError:
            return web.json_response({"status": "bad_request"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"status": "bad_request"}, status=400)
        update = Update.de_json(payload, self._application.bot)
        if update is None:
            return web.json_response({"status": "bad_request"}, status=400)
        await self._application.update_queue.put(update)
        return web.json_response({"status": "accepted"})

    async def start(self) -> None:
        self._runner = web.AppRunner(self.build(), access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "0.0.0.0", self._port)
        try:
            await site.start()
        except OSError as exc:
            logger.error("http server could not take port %s: %s", self._port, exc)
            await self._runner.cleanup()
            self._runner = None
            return
        logger.info("http server listening on :%s", self._port)

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
