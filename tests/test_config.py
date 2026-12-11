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
