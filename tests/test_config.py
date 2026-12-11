from __future__ import annotations

import pytest
from pydantic import ValidationError

from chef.config import Settings
from tests.conftest import TOKEN


def build(monkeypatch, **env: str) -> Settings:
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return Settings(_env_file=None)


def test_missing_token_is_rejected(monkeypatch):
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_token_must_look_like_a_bot_token(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "not-a-token")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_postgres_url_is_rewritten_for_asyncpg(monkeypatch):
    url = "postgres://chef_user@db-host:5432/chef"
    expected = "postgresql+asyncpg://chef_user@db-host:5432/chef"
    assert build(monkeypatch, DATABASE_URL=url).database_url == expected


def test_admin_ids_are_parsed(monkeypatch):
    settings = build(monkeypatch, ADMIN_IDS=" 11, 22 ,")
    assert settings.admin_id_set == frozenset({11, 22})


def test_admin_ids_reject_text(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, ADMIN_IDS="11,ali")


def test_order_execution_is_locked(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, TRADE_EXECUTION_ENABLED="true")


def test_leverage_cap_cannot_exceed_five(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, DEFAULT_MAX_LEVERAGE="10")


def test_risk_default_cannot_exceed_cap(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, RISK_PER_TRADE_DEFAULT="0.8", MAX_RISK_PER_TRADE="0.5")


def test_local_default_is_sqlite(monkeypatch):
    assert build(monkeypatch).database_url.startswith("sqlite+aiosqlite")



def test_webhook_needs_a_secret(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, WEBHOOK_BASE_URL="https://chef.example.com")


def test_webhook_secret_needs_a_base_url(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, WEBHOOK_SECRET="test-secret")


def test_webhook_url_is_composed(monkeypatch):
    settings = build(monkeypatch, WEBHOOK_BASE_URL="https://chef.example.com/", WEBHOOK_SECRET="test-secret")
    assert settings.webhook_enabled
    assert settings.webhook_url == "https://chef.example.com/telegram/webhook"


def test_webhook_base_url_must_be_https(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, WEBHOOK_BASE_URL="http://chef.example.com", WEBHOOK_SECRET="test-secret")


def test_webhook_secret_rejects_illegal_characters(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, WEBHOOK_BASE_URL="https://chef.example.com", WEBHOOK_SECRET="bad secret!")


def test_polling_is_the_default(monkeypatch):
    assert build(monkeypatch).webhook_enabled is False



def test_default_http_port(monkeypatch):
    # 8080 and 8081 belong to the other services on the same server.
    assert build(monkeypatch).port == 8082



def test_telegram_proxy_is_accepted(monkeypatch):
    settings = build(monkeypatch, TELEGRAM_PROXY="http://127.0.0.1:10809")
    assert settings.telegram_proxy == "http://127.0.0.1:10809"


def test_telegram_proxy_needs_a_scheme(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, TELEGRAM_PROXY="127.0.0.1:10809")



def test_empty_telegram_proxy_means_no_proxy(monkeypatch):
    assert build(monkeypatch, TELEGRAM_PROXY="").telegram_proxy == ""



def test_market_base_url_must_be_https(monkeypatch):
    with pytest.raises(ValidationError):
        build(monkeypatch, MARKET_BASE_URL="http://fapi.binance.com")


def test_market_proxy_falls_back_to_the_telegram_proxy(monkeypatch):
    settings = build(monkeypatch, TELEGRAM_PROXY="http://127.0.0.1:20171")
    assert settings.market_proxy_url == "http://127.0.0.1:20171"


def test_market_proxy_can_be_set_on_its_own(monkeypatch):
    settings = build(monkeypatch, MARKET_PROXY="socks5://127.0.0.1:20170")
    assert settings.market_proxy_url == "socks5://127.0.0.1:20170"
