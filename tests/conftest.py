"""Shared test setup."""

from __future__ import annotations

import pytest

from chef.config import Settings
from chef.db.engine import create_engine
from chef.db.migrations import run_migrations

# Shaped like a real token (digits, colon, 35 chars) so the Telegram library accepts it; not a real one.
TOKEN = "123456789:" + "A" * 35
ADMIN_ID = 999


@pytest.fixture
def settings(monkeypatch) -> Settings:
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("ADMIN_IDS", str(ADMIN_ID))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return Settings(_env_file=None)


@pytest.fixture
async def engine(tmp_path):
    engine = create_engine(f"sqlite+aiosqlite:///{tmp_path / 'chef-test.db'}")
    await run_migrations(engine)
    yield engine
    await engine.dispose()
