from __future__ import annotations

import pytest

from chef.db import repo
from chef.db.engine import create_session_factory
from chef.db.migrations import run_migrations

DEFAULTS = {
    "risk_per_trade_pct": 0.5,
    "max_leverage": 5,
    "max_open_positions": 3,
    "daily_loss_limit_pct": 3.0,
}


@pytest.fixture
async def session(engine):
    factory = create_session_factory(engine)
    async with factory() as session:
        yield session


async def test_migrations_are_idempotent(engine):
    assert await run_migrations(engine) == 5


async def test_user_is_created_once_with_defaults(session):
    first = await repo.ensure_user(session, 42, username="a", first_name="A", defaults=DEFAULTS)
    second = await repo.ensure_user(session, 42, username="b", first_name="B", defaults=DEFAULTS)

    assert first["id"] == second["id"]
    assert await repo.count_users(session) == 1
    values = await repo.get_settings(session, first["id"])
    assert float(values["risk_per_trade_pct"]) == pytest.approx(0.5)
    assert int(values["max_leverage"]) == 5
    assert values["account_balance"] is None


async def test_role_follows_admin_list(session):
    user = await repo.ensure_user(session, 42, defaults=DEFAULTS)
    assert user["role"] == "user"
    promoted = await repo.ensure_user(session, 42, role="admin", defaults=DEFAULTS)
    assert promoted["role"] == "admin"


async def test_update_settings_ignores_unknown_fields(session):
    user = await repo.ensure_user(session, 42, defaults=DEFAULTS)
    values = await repo.update_settings(
        session, user["id"], {"risk_per_trade_pct": 0.75, "role": "admin", "evil": 1}
    )
    assert float(values["risk_per_trade_pct"]) == pytest.approx(0.75)
    assert "role" not in values


async def test_flags_roundtrip(session):
    assert await repo.get_flag(session, "maintenance") is False
    await repo.set_flag(session, "maintenance", True)
    assert await repo.get_flag(session, "maintenance") is True
    await repo.set_flag(session, "maintenance", False)
    assert await repo.get_flag(session, "maintenance") is False


async def test_audit_events_are_recorded(session):
    await repo.log_event(session, "admin_denied", telegram_id=7, detail={"reason": "not admin"})
    events = await repo.recent_events(session)
    assert [event["kind"] for event in events] == ["admin_denied"]


async def test_ping_and_schema_version(session):
    assert await repo.ping(session) is True
    assert await repo.schema_version(session) == 5
