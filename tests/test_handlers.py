from __future__ import annotations

from types import SimpleNamespace

import pytest
from telegram.ext import ApplicationHandlerStop, CommandHandler

from chef.bot import middleware
from chef.bot.app import build_application
from chef.bot.handlers import admin, core, scanner, settings_cmds
from chef.bot.state import AppState, default_setting_values
from chef.constants import FLAG_MAINTENANCE, STATE_KEY, USER_KEY
from chef.db import repo
from chef.db.engine import create_session_factory
from chef.security import RateLimiter
from chef.services.runtime import Runtime
from tests.conftest import ADMIN_ID


class FakeUser:
    def __init__(self, telegram_id: int = 42) -> None:
        self.id = telegram_id
        self.username = f"user{telegram_id}"
        self.first_name = "Tester"


class FakeMessage:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def reply_text(self, text: str, **kwargs) -> None:
        self.sent.append(text)


def make_update(telegram_id: int = 42):
    message = FakeMessage()
    update = SimpleNamespace(effective_user=FakeUser(telegram_id), effective_message=message)
    return update, message


def make_context(state: AppState, args: list[str] | None = None):
    application = SimpleNamespace(bot_data={STATE_KEY: state})
    return SimpleNamespace(application=application, args=args or [], user_data={})


@pytest.fixture
def state(settings, engine) -> AppState:
    return AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(settings.rate_limit_per_minute),
        setting_defaults=default_setting_values(settings),
    )


async def test_start_never_echoes_the_bot_token(state, settings):
    update, message = make_update()
    await core.start(update, make_context(state))
    assert message.sent
    assert settings.bot_token not in message.sent[0]


async def test_gate_creates_one_user_and_caches_the_id(state):
    context = make_context(state)
    update, _ = make_update()
    await middleware.gate(update, context)
    await middleware.gate(update, context)

    assert context.user_data[USER_KEY]
    async with state.session_factory() as session:
        assert await repo.count_users(session) == 1


async def test_gate_rate_limits_a_flood(state):
    state.limiter = RateLimiter(limit=1)
    update, message = make_update()
    await middleware.gate(update, make_context(state))
    with pytest.raises(ApplicationHandlerStop):
        await middleware.gate(update, make_context(state))
    assert "زیاد" in message.sent[-1]


async def test_maintenance_blocks_regular_users(state):
    async with state.session_factory() as session:
        await repo.set_flag(session, FLAG_MAINTENANCE, True)
        await session.commit()

    update, message = make_update()
    with pytest.raises(ApplicationHandlerStop):
        await middleware.gate(update, make_context(state))
    assert "تعمیر" in message.sent[0]


async def test_maintenance_lets_admins_through(state):
    async with state.session_factory() as session:
        await repo.set_flag(session, FLAG_MAINTENANCE, True)
        await session.commit()

    update, message = make_update(ADMIN_ID)
    await middleware.gate(update, make_context(state))
    assert message.sent == []


async def test_risk_command_accepts_persian_digits(state):
    context = make_context(state, args=["۰.۷"])
    update, message = make_update()
    await middleware.gate(update, context)
    await settings_cmds.risk_command(update, context)

    async with state.session_factory() as session:
        values = await repo.get_settings(session, context.user_data[USER_KEY])
    assert float(values["risk_per_trade_pct"]) == pytest.approx(0.7)
    assert "0.7" in message.sent[-1]


async def test_risk_command_rejects_above_cap(state):
    context = make_context(state, args=["3"])
    update, message = make_update()
    await middleware.gate(update, context)
    await settings_cmds.risk_command(update, context)

    async with state.session_factory() as session:
        values = await repo.get_settings(session, context.user_data[USER_KEY])
    assert float(values["risk_per_trade_pct"]) == pytest.approx(state.settings.risk_per_trade_default)
    assert "عدد" in message.sent[-1]


async def test_leverage_is_capped_at_five(state):
    context = make_context(state, args=["10"])
    update, message = make_update()
    await middleware.gate(update, context)
    await settings_cmds.leverage_command(update, context)

    async with state.session_factory() as session:
        values = await repo.get_settings(session, context.user_data[USER_KEY])
    assert int(values["max_leverage"]) == state.settings.default_max_leverage
    assert "عدد" in message.sent[-1]


async def test_balance_can_be_set_and_cleared(state):
    context = make_context(state, args=["1250.5"])
    update, message = make_update()
    await middleware.gate(update, context)
    await settings_cmds.balance_command(update, context)

    async with state.session_factory() as session:
        values = await repo.get_settings(session, context.user_data[USER_KEY])
    assert float(values["account_balance"]) == pytest.approx(1250.5)
    assert "1,250.50" in message.sent[-1]

    context.args = ["clear"]
    await settings_cmds.balance_command(update, context)
    async with state.session_factory() as session:
        values = await repo.get_settings(session, context.user_data[USER_KEY])
    assert values["account_balance"] is None


async def test_admin_panel_is_admin_only(state):
    update, message = make_update()
    await admin.admin_panel(update, make_context(state))
    assert "ادمین" in message.sent[0]


async def test_admin_panel_shows_events_for_admin(state):
    update, message = make_update(ADMIN_ID)
    await admin.admin_panel(update, make_context(state))
    assert "پنل مدیریت" in message.sent[0]
    assert "رخداد" in message.sent[0]


async def test_maintenance_command_toggles_the_flag(state):
    context = make_context(state, args=["on"])
    update, message = make_update(ADMIN_ID)
    await admin.maintenance_command(update, context)

    async with state.session_factory() as session:
        assert await repo.get_flag(session, FLAG_MAINTENANCE) is True
    assert "فعال" in message.sent[-1]


async def test_status_reports_engines_honestly(state):
    update, message = make_update()
    await core.status_command(update, make_context(state))
    text = message.sent[0]
    assert "فاز ۲ — پیکربندی نشده" in text
    assert "سفارش‌گذاری واقعی: قفل" in text


async def test_scan_without_an_engine_says_so(state):
    update, message = make_update()
    await scanner.scan_command(update, make_context(state))
    assert "پیکربندی نشده" in message.sent[0]


def test_application_registers_every_phase1_command(settings, engine):
    application = build_application(settings, engine=engine)
    names: set[str] = set()
    for group in application.handlers.values():
        for handler in group:
            if isinstance(handler, CommandHandler):
                names.update(handler.commands)

    expected = {
        "start", "help", "status", "settings", "risk", "leverage", "balance", "admin",
        "scan", "flow", "signal", "signals", "position", "news", "backtest", "paper",
        "performance", "dev", "ask", "report", "watchlist", "analyze", "maintenance",
        "market", "btc", "eth",
    }
    assert expected <= names
    assert len(application.handlers[-1]) == 1  # the gate middleware
