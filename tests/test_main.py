"""What the process does when the first Telegram calls do not get through."""

from __future__ import annotations

from types import SimpleNamespace

from telegram.error import TimedOut

from chef.bot import app as bot_app
from tests.conftest import TOKEN


def _times_out(calls: list[dict] | None = None):
    def build(settings) -> SimpleNamespace:
        def run_polling(**kwargs) -> None:
            if calls is not None:
                calls.append(kwargs)
            raise TimedOut("timed out")

        return SimpleNamespace(run_polling=run_polling)

    return build


def test_startup_retries_the_first_telegram_calls(monkeypatch, capsys):
    calls: list[dict] = []
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.delenv("WEBHOOK_BASE_URL", raising=False)
    monkeypatch.setattr(bot_app, "build_application", _times_out(calls))

    assert bot_app.main() == 3
    assert calls[0]["bootstrap_retries"] >= 3


def test_a_timeout_without_a_proxy_says_to_set_one(monkeypatch, capsys):
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.delenv("TELEGRAM_PROXY", raising=False)
    monkeypatch.delenv("WEBHOOK_BASE_URL", raising=False)
    monkeypatch.setattr(bot_app, "build_application", _times_out())

    assert bot_app.main() == 3
    logged = capsys.readouterr().err
    assert "telegram proxy: not configured" in logged
    assert "set TELEGRAM_PROXY" in logged


def test_a_timeout_with_a_proxy_points_at_the_proxy(monkeypatch, capsys):
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.delenv("WEBHOOK_BASE_URL", raising=False)
    monkeypatch.setattr(bot_app, "build_application", _times_out())

    assert bot_app.main() == 3
    logged = capsys.readouterr().err
    assert "telegram proxy: configured" in logged
    assert "TELEGRAM_PROXY is set but it did not work" in logged
