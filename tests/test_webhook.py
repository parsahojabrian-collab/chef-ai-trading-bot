from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient, TestServer
from telegram.ext import Application

from chef.services.http_server import HttpServer
from tests.conftest import TOKEN

SECRET = "test-webhook-secret"
PATH = "/telegram/webhook"

UPDATE = {
    "update_id": 1,
    "message": {
        "message_id": 1,
        "date": 1765000000,
        "chat": {"id": 42, "type": "private"},
        "from": {"id": 42, "is_bot": False, "first_name": "T"},
        "text": "/status",
    },
}


async def probe_ok() -> dict:
    return {"status": "ok", "db": True, "version": "test"}


@pytest.fixture
def telegram_app() -> Application:
    return Application.builder().token(TOKEN).build()


def serve(application: Application, *, with_webhook: bool = True) -> HttpServer:
    return HttpServer(
        port=0,
        application=application,
        probe=probe_ok,
        webhook_path=PATH if with_webhook else None,
        webhook_secret=SECRET if with_webhook else None,
    )


async def test_health_route_reports_ok(telegram_app):
    async with TestClient(TestServer(serve(telegram_app).build())) as client:
        response = await client.get("/healthz")
        assert response.status == 200
        assert (await response.json())["status"] == "ok"


async def test_webhook_rejects_a_wrong_secret(telegram_app):
    async with TestClient(TestServer(serve(telegram_app).build())) as client:
        response = await client.post(PATH, json=UPDATE, headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"})
        assert response.status == 403
    assert telegram_app.update_queue.empty()


async def test_webhook_rejects_a_missing_secret(telegram_app):
    async with TestClient(TestServer(serve(telegram_app).build())) as client:
        response = await client.post(PATH, json=UPDATE)
        assert response.status == 403
    assert telegram_app.update_queue.empty()


async def test_webhook_queues_the_update(telegram_app):
    async with TestClient(TestServer(serve(telegram_app).build())) as client:
        response = await client.post(PATH, json=UPDATE, headers={"X-Telegram-Bot-Api-Secret-Token": SECRET})
        assert response.status == 200
    queued = telegram_app.update_queue.get_nowait()
    assert queued.update_id == 1


async def test_webhook_is_not_exposed_in_polling_mode(telegram_app):
    server = serve(telegram_app, with_webhook=False)
    async with TestClient(TestServer(server.build())) as client:
        response = await client.post(PATH, json=UPDATE)
        assert response.status == 404


async def test_unknown_path_is_404(telegram_app):
    async with TestClient(TestServer(serve(telegram_app).build())) as client:
        assert (await client.get("/admin")).status == 404
