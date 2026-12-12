from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import text

from chef.bot.handlers import position as position_handlers
from chef.bot.state import AppState, default_setting_values
from chef.constants import STATE_KEY, USER_KEY
from chef.db import repo
from chef.db.engine import create_session_factory
from chef.risk import OK, REJECTED, RiskEngine, plan_position, symbol_group
from chef.security import RateLimiter
from chef.services.runtime import Runtime

NOW = 1_800_000_000_000


def plan(**overrides):
    values = {
        "symbol": "BTCUSDT",
        "direction": "long",
        "balance": 10_000.0,
        "risk_pct": 0.5,
        "entry": 100.0,
        "stop": 99.0,
        "leverage": 5,
        "net_rr": 2.0,
        "min_notional": 5.0,
        "step_size": 0.001,
    }
    values.update(overrides)
    return plan_position(**values)


def test_sizing_follows_the_risk_and_stop_distance():
    result = plan()
    assert result.status == OK
    assert result.risk_amount == pytest.approx(50.0)
    assert result.stop_distance == pytest.approx(1.0)
    assert result.stop_distance_pct == pytest.approx(1.0)
    assert result.quantity == pytest.approx(50.0)
    assert result.notional == pytest.approx(5_000.0)
    assert result.margin == pytest.approx(1_000.0)
    assert result.fees == pytest.approx(5.0)
    assert result.slippage == pytest.approx(1.5)
    assert result.total_cost == pytest.approx(6.5)
    assert result.expected_profit == pytest.approx(100.0)
    assert result.max_loss == pytest.approx(56.5)


def test_the_quantity_is_rounded_down_to_the_step():
    result = plan(step_size=3.0, min_notional=1.0)
    assert result.quantity == pytest.approx(48.0)
    assert result.notional == pytest.approx(4_800.0)


def test_an_order_below_the_exchange_minimum_is_refused():
    result = plan(min_notional=6_000.0)
    assert result.status == REJECTED
    assert any("حداقل صرافی" in reason for reason in result.reasons)


def test_margin_above_the_balance_is_refused():
    result = plan(balance=1_000.0, entry=100.0, stop=99.9, leverage=1, min_notional=1.0)
    assert result.status == REJECTED
    assert any("مارجین" in reason for reason in result.reasons)


def test_the_leverage_cap_is_enforced():
    result = plan(leverage=10)
    assert result.status == REJECTED
    assert any("اهرم" in reason for reason in result.reasons)


def test_the_risk_cap_is_enforced():
    result = plan(risk_pct=2.0)
    assert result.status == REJECTED
    assert any("سقف" in reason for reason in result.reasons)


def test_the_stop_must_sit_on_the_right_side():
    result = plan(direction="long", stop=101.0)
    assert result.status == REJECTED
    assert any("حد ضرر" in reason for reason in result.reasons)


def test_an_unknown_balance_is_never_guessed():
    result = plan(balance=None)
    assert result.status == REJECTED
    assert any("موجودی" in reason for reason in result.reasons)
    assert result.quantity == 0.0


def test_symbols_share_one_majors_group():
    assert symbol_group("BTCUSDT") == "majors"
    assert symbol_group("ethusdt") == "majors"
    assert symbol_group("SOLUSDT") == "SOLUSDT"


@pytest.fixture
def risk_engine(settings, engine) -> RiskEngine:
    return RiskEngine(session_factory=create_session_factory(engine), settings=settings)


async def request(risk_engine: RiskEngine, **overrides):
    values = {
        "telegram_id": 42,
        "symbol": "BTCUSDT",
        "direction": "long",
        "entry": 100.0,
        "stop": 99.0,
        "balance": 10_000.0,
        "risk_pct": 0.5,
        "leverage": 5,
        "net_rr": 2.0,
        "min_notional": 5.0,
        "step_size": 0.001,
        "now_ms": NOW,
    }
    values.update(overrides)
    return await risk_engine.plan(**values)


async def test_a_second_position_on_the_same_symbol_is_refused(risk_engine):
    first = await request(risk_engine)
    assert first.status == OK
    second = await request(risk_engine)
    assert second.status == REJECTED
    assert any("مارتینگل" in reason for reason in second.reasons)


async def test_a_correlated_symbol_is_refused(risk_engine):
    assert (await request(risk_engine)).status == OK
    eth = await request(risk_engine, symbol="ETHUSDT")
    assert eth.status == REJECTED
    assert any("گروه همبسته" in reason for reason in eth.reasons)


async def test_an_unrelated_symbol_is_allowed(risk_engine):
    assert (await request(risk_engine)).status == OK
    other = await request(risk_engine, symbol="SOLUSDT", entry=20.0, stop=19.5)
    assert other.status == OK


async def test_the_daily_loss_limit_stops_new_risk(risk_engine, engine):
    async with create_session_factory(engine)() as session:
        await session.execute(
            text(
                "INSERT INTO risk_positions (id, telegram_id, symbol, group_name, direction, entry, "
                "stop, quantity, notional, margin, leverage, risk_amount, status, pnl_usd, "
                "opened_at_ms, closed_at_ms) VALUES ('x', 42, 'BTCUSDT', 'majors', 'long', 100, 99, "
                "1, 100, 20, 5, 50, 'CLOSED', -500, :now, :now)"
            ),
            {"now": NOW},
        )
        await session.commit()
    decision = await request(risk_engine)
    assert decision.status == REJECTED
    assert any("حد ضرر روزانه" in reason for reason in decision.reasons)


async def test_a_fresh_loss_keeps_a_cooldown(risk_engine, engine):
    async with create_session_factory(engine)() as session:
        await session.execute(
            text(
                "INSERT INTO risk_positions (id, telegram_id, symbol, group_name, direction, entry, "
                "stop, quantity, notional, margin, leverage, risk_amount, status, pnl_usd, "
                "opened_at_ms, closed_at_ms) VALUES ('y', 42, 'SOLUSDT', 'SOLUSDT', 'long', 20, 19, "
                "1, 20, 4, 5, 5, 'CLOSED', -2, :now, :now)"
            ),
            {"now": NOW - 60_000},
        )
        await session.commit()
    decision = await request(risk_engine)
    assert decision.status == REJECTED
    assert any("خنک‌شدن" in reason for reason in decision.reasons)


class FakeUser:
    def __init__(self, telegram_id: int = 42) -> None:
        self.id = telegram_id
        self.username = "tester"
        self.first_name = "Tester"


class FakeMessage:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def reply_text(self, text: str, **kwargs) -> None:
        self.sent.append(text)


class FakeMarket:
    async def symbol_info(self, symbol: str):
        return SimpleNamespace(min_notional=5.0, step_size=0.001)

    def status(self):
        return {"last_ok_ms": NOW}


async def insert_signal(engine) -> None:
    async with create_session_factory(engine)() as session:
        await session.execute(
            text(
                "INSERT INTO signals (id, symbol, direction, status, timeframe, entry_low, entry_high, "
                "entry_ref, stop_loss, tp1, tp2, gross_rr, net_rr, risk_pct, created_at_ms, "
                "updated_at_ms, expires_at_ms) VALUES ('sig1', 'BTCUSDT', 'long', 'ACTIVE', '15m', "
                "98, 100, 100, 96, 108, 112, 2.0, 1.9, 0.5, :now, :now, :expires)"
            ),
            {"now": NOW, "expires": NOW + 3_600_000},
        )
        await session.execute(
            text(
                "INSERT INTO users (id, telegram_id, role) VALUES ('u1', 42, 'user')"
            )
        )
        await session.execute(
            text(
                "INSERT INTO user_settings (user_id, risk_per_trade_pct, max_leverage, account_balance) "
                "VALUES ('u1', 0.5, 5, 10000)"
            )
        )
        await session.commit()


async def test_position_command_prints_the_size(settings, engine, risk_engine):
    await insert_signal(engine)
    state = AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(100),
        setting_defaults=default_setting_values(settings),
        market=FakeMarket(),
        risk=risk_engine,
    )
    message = FakeMessage()
    update = SimpleNamespace(effective_user=FakeUser(), effective_message=message)
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={STATE_KEY: state}), args=[], user_data={USER_KEY: "u1"}
    )
    await position_handlers.position_command(update, context)
    text_sent = message.sent[0]
    assert "محاسبه حجم BTCUSDT" in text_sent
    assert "حجم:" in text_sent
    assert "USDT" in text_sent
    assert "نه سفارش" in text_sent


async def test_position_command_without_a_signal_says_so(settings, engine, risk_engine):
    state = AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(100),
        setting_defaults=default_setting_values(settings),
        market=FakeMarket(),
        risk=risk_engine,
    )
    message = FakeMessage()
    update = SimpleNamespace(effective_user=FakeUser(), effective_message=message)
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={STATE_KEY: state}), args=[], user_data={}
    )
    await position_handlers.position_command(update, context)
    assert "ارزیابی‌ای" in message.sent[0]
    assert "/signal" in message.sent[0]



async def test_position_explains_a_rejected_signal(settings, engine, risk_engine):
    async with create_session_factory(engine)() as session:
        await session.execute(
            text(
                "INSERT INTO users (id, telegram_id, role) VALUES ('u1', 42, 'user')"
            )
        )
        await session.execute(
            text(
                "INSERT INTO signals (id, symbol, direction, status, timeframe, entry_low, entry_high, "
                "entry_ref, stop_loss, tp1, tp2, gross_rr, net_rr, risk_pct, created_at_ms, "
                "updated_at_ms, expires_at_ms) VALUES ('sig2', 'BTCUSDT', 'long', 'NO TRADE', '15m', "
                "98, 100, 100, 96, 101, 105, 0.7, 0.6, 0.5, :now, :now, :expires)"
            ),
            {"now": NOW, "expires": NOW + 3_600_000},
        )
        await session.commit()

    state = AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(100),
        setting_defaults=default_setting_values(settings),
        market=FakeMarket(),
        risk=risk_engine,
    )
    message = FakeMessage()
    update = SimpleNamespace(effective_user=FakeUser(), effective_message=message)
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={STATE_KEY: state}), args=[], user_data={USER_KEY: "u1"}
    )
    await position_handlers.position_command(update, context)
    assert "NO TRADE" in message.sent[0]
    assert "حجم معنی ندارد" in message.sent[0]
