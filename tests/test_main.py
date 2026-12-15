"""What the process says when Telegram cannot be reached from this host."""

from __future__ import annotations

from types import SimpleNamespace

from telegram.error import TimedOut

from chef.bot import app as bot_app
from tests.conftest import TOKEN


def _times_out(settings) -> SimpleNamespace:
    def run_polling(**kwargs) -> None:
        raise TimedOut("timed out")

    return SimpleNamespace(run_polling=run_polling)


def test_a_timeout_without_a_proxy_says_to_set_one(monkeypatch, capsys):
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.delenv("TELEGRAM_PROXY", raising=False)
    monkeypatch.delenv("WEBHOOK_BASE_URL", raising=False)
    monkeypatch.setattr(bot_app, "build_application", _times_out)

    assert bot_app.main() == 3
    logged = capsys.readouterr().err
    assert "telegram proxy: not configured" in logged
    assert "set TELEGRAM_PROXY" in logged


def test_a_timeout_with_a_proxy_points_at_the_proxy(monkeypatch, capsys):
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.delenv("WEBHOOK_BASE_URL", raising=False)
    monkeypatch.setattr(bot_app, "build_application", _times_out)

    assert bot_app.main() == 3
    logged = capsys.readouterr().err
    assert "telegram proxy: configured" in logged
    assert "TELEGRAM_PROXY is set but it did not work" in logged
