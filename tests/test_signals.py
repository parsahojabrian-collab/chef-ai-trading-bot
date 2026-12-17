from __future__ import annotations

import pytest
from sqlalchemy import text

from chef.analysis.engine import Picture, TimeframeView
from chef.analysis.structure import Zone
from chef.bot import texts
from chef.db.engine import create_session_factory
from chef.derivatives.models import DerivativesSnapshot
from chef.market.models import Candle
from chef.signal_engine import ACTIVE, EXPIRED, INVALIDATED, NO_TRADE, WAIT, evaluate, store
from chef.signal_engine.engine import SignalEngine
from tests.conftest import TOKEN  # noqa: F401 - keeps the settings fixture importable

ATR = 10.0


def picture(
    *,
    bias: str = "up",
    zones: tuple[Zone, ...] = (),
    confirmations: dict[str, str] | None = None,
) -> Picture:
    structure = "up" if bias == "up" else "down"
    view = TimeframeView(
        "1h", "structure", bias, structure, "BOS", 60.0, 0.01, ATR, 100.0, 1.0, 1.0, 60
    )
    return Picture(
        symbol="BTCUSDT",
        bias=bias,
        bias_sources=("4h",),
        views={"1h": view},
        zones=zones,
        confirmations=confirmations if confirmations is not None else {"ساختار": "1h", "مومنتوم": "RSI/MACD"},
        conflicts=(),
        invalidation=("بسته شدن زیر ۹۵",),
        opposing="سناریوی مخالف: بسته شدن زیر سطح ابطال",
        notes=(),
        at_ms=0,
    )


def flow(ratio: float = 1.25) -> DerivativesSnapshot:
    return DerivativesSnapshot(
        symbol="BTCUSDT",
        fetched_at_ms=0,
        open_interest=1000.0,
        oi_change_pct={"1h": 1.0, "4h": 2.0, "24h": 3.0},
        taker_buy_sell_ratio=ratio,
        cvd=100.0,
        book_imbalance=0.05,
    )


def candle(
    price: float,
    *,
    interval: str = "5m",
    open_price: float | None = None,
    low: float | None = None,
    close_time_ms: int = 1,
) -> Candle:
    opened = open_price if open_price is not None else price - 0.5
    return Candle(
        "BTCUSDT",
        interval,
        0,
        close_time_ms,
        opened,
        price + 0.5,
        low if low is not None else opened - 0.5,
        price,
        10.0,
        100.0,
        2,
        True,
        0,
    )


def trigger_candles(direction: str = "long") -> dict[str, list[Candle]]:
    if direction == "long":
        return {"5m": [candle(100.0), candle(100.5), candle(101.0)]}
    return {"5m": [candle(101.0), candle(100.5), candle(100.0, open_price=100.5)]}


def zones() -> tuple[Zone, ...]:
    return (
        Zone("support", 96.0, 98.0, 5, 0),
        Zone("resistance", 110.0, 112.0, 8, 0),
    )


def evaluate_up(**kwargs):
    return evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=zones()),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
        risk_pct=0.5,
        **kwargs,
    )


def test_a_complete_setup_turns_active():
    decision = evaluate_up()
    assert decision.status == ACTIVE
    candidate = decision.candidate
    assert candidate is not None
    assert candidate.direction == "long"
    assert candidate.stop_loss < 96.0
    assert candidate.tp1 > candidate.entry_ref
    assert candidate.net_rr >= 2.0
    assert decision.reasons == ()


def test_a_thin_risk_reward_is_no_trade():
    tight = (
        Zone("support", 96.0, 98.0, 5, 0),
        Zone("resistance", 100.5, 101.0, 8, 0),
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=tight),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == NO_TRADE
    assert decision.candidate is not None
    assert decision.candidate.net_rr < 2.0
    assert any("R:R" in reason for reason in decision.reasons)


def test_a_range_bias_is_no_trade():
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(bias="range", zones=zones()),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == NO_TRADE
    assert decision.candidate is None


def test_a_missing_entry_confirmation_waits():
    stalls = {"5m": [candle(101.0), candle(100.5), candle(100.2, open_price=100.9)]}
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=zones()),
        flow=flow(),
        candles_by_interval=stalls,
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == WAIT
    assert any("۵ دقیقه" in reason for reason in decision.reasons)


def test_far_from_the_zone_it_waits():
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=zones()),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=140.0,
        at_ms=1_000,
    )
    assert decision.status == WAIT


def test_a_contradicting_order_flow_blocks_the_setup():
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=zones()),
        flow=flow(ratio=0.7),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == WAIT
    assert any("مشتقات" in reason for reason in decision.reasons)


def test_without_atr_there_is_no_trade():
    view = TimeframeView("1h", "structure", "up", "up", None, 60.0, 0.01, None, 100.0, 1.0, 1.0, 60)
    bare = Picture(
        symbol="BTCUSDT",
        bias="up",
        bias_sources=("4h",),
        views={"1h": view},
        zones=zones(),
        confirmations={},
        conflicts=(),
        invalidation=(),
        opposing="",
        notes=(),
        at_ms=0,
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=bare,
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == NO_TRADE
    assert any("ATR" in reason for reason in decision.reasons)


def test_signal_text_has_every_required_line(settings):
    decision = evaluate_up()
    market = type("Market", (), {"fetched_at_ms": 1_000})()
    text = texts.signal_text(decision, market, settings)
    for label in (
        "Symbol:",
        "Direction: LONG",
        "Status: ACTIVE",
        "Entry Zone:",
        "Entry Confirmation:",
        "Stop Loss:",
        "TP1:",
        "TP2:",
        "Risk / Reward:",
        "Market Structure:",
        "Liquidity Analysis:",
        "Volume Analysis:",
        "Derivatives Analysis:",
        "Opposing Scenario:",
        "Invalidation Conditions:",
        "Risk Recommendation:",
        "Data Timestamp:",
        "Confidence: اعلام نمی‌شود",
    ):
        assert label in text


def test_no_trade_text_says_do_not_trade(settings):
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(bias="range", zones=zones()),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    market = type("Market", (), {"fetched_at_ms": 1_000})()
    assert "معامله نکن" in texts.signal_text(decision, market, settings)


async def test_a_signal_is_stored_and_listed(engine):
    decision = evaluate_up()
    async with create_session_factory(engine)() as session:
        signal_id = await store.insert_signal(session, decision, expires_at_ms=10_000)
        await session.commit()
    assert signal_id is not None
    async with create_session_factory(engine)() as session:
        rows = await store.recent_signals(session)
    assert len(rows) == 1
    assert rows[0]["status"] == ACTIVE
    assert float(rows[0]["net_rr"]) >= 2.0
    assert "BTCUSDT" in texts.signal_list(rows)


async def test_a_stop_closes_the_signal_as_invalidated(engine):
    decision = evaluate_up()
    async with create_session_factory(engine)() as session:
        await store.insert_signal(session, decision, expires_at_ms=10_000)
        await session.commit()
    async with create_session_factory(engine)() as session:
        rows = await store.open_signals(session, symbol="BTCUSDT")
        changes = await store.track(
            session, rows, [candle(90.0, low=90.0, close_time_ms=2_000)], now_ms=1_000
        )
        await session.commit()
        latest = (await session.execute(text("SELECT status FROM signals"))).scalar_one()
    assert changes and changes[0]["status"] == INVALIDATED
    assert latest == INVALIDATED


async def test_an_old_signal_expires(engine):
    decision = evaluate_up()
    async with create_session_factory(engine)() as session:
        await store.insert_signal(session, decision, expires_at_ms=1_500)
        await session.commit()
    async with create_session_factory(engine)() as session:
        rows = await store.open_signals(session, symbol="BTCUSDT")
        changes = await store.track(session, rows, [], now_ms=2_000)
        await session.commit()
    assert changes and changes[0]["status"] == EXPIRED


def test_the_engine_reports_only_after_a_run():
    engine = SignalEngine()
    assert engine.status()["ok"] is False
    engine.evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=zones()),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=77,
    )
    assert engine.status()["ok"] is True
    assert engine.status()["last_at_ms"] == 77


def test_short_setup_mirrors_the_long_one():
    view = TimeframeView(
        "1h", "structure", "down", "down", "BOS down", 40.0, -0.01, ATR, 100.0, -1.0, -1.0, 60
    )
    down = Picture(
        symbol="BTCUSDT",
        bias="down",
        bias_sources=("4h",),
        views={"1h": view},
        zones=(Zone("resistance", 102.0, 104.0, 5, 0), Zone("support", 90.0, 92.0, 8, 0)),
        confirmations={"ساختار": "1h", "مومنتوم": "RSI/MACD"},
        conflicts=(),
        invalidation=("بسته شدن بالای ۱۰۵",),
        opposing="",
        notes=(),
        at_ms=0,
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=down,
        flow=flow(ratio=0.75),
        candles_by_interval=trigger_candles("short"),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == ACTIVE
    candidate = decision.candidate
    assert candidate is not None and candidate.direction == "short"
    assert candidate.stop_loss > candidate.entry_ref
    assert candidate.tp1 < candidate.entry_ref



def test_a_single_price_level_cannot_be_an_entry_zone():
    flat = (
        Zone("support", 98.0, 98.0, 5, 0),
        Zone("resistance", 110.0, 112.0, 8, 0),
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=flat),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == NO_TRADE
    assert decision.candidate is None
    assert any("پهنا" in reason for reason in decision.reasons)


def test_rejection_lists_every_blocker(settings):
    stalls = {"5m": [candle(101.0), candle(100.5), candle(100.2, open_price=100.9)]}
    tight = (
        Zone("support", 96.0, 98.0, 5, 0),
        Zone("resistance", 100.5, 101.0, 8, 0),
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=tight),
        flow=flow(),
        candles_by_interval=stalls,
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == NO_TRADE
    assert any("۵ دقیقه" in reason for reason in decision.reasons)
    assert any("R:R" in reason for reason in decision.reasons)


def test_a_negative_net_ratio_is_not_printed():
    assert "بی‌معنی" in texts._rr(-0.04)
    assert "بی‌معنی" not in texts._rr(2.4)



def test_a_flat_level_is_skipped_in_favour_of_a_real_zone():
    mixed = (
        Zone("support", 90.0, 92.0, 4, 0),
        Zone("resistance", 101.0, 101.0, 5, 0),  # a level, no width
        Zone("resistance", 104.0, 106.0, 6, 0),  # a real supply zone
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(bias="down", zones=mixed),
        flow=flow(ratio=0.75),
        candles_by_interval=trigger_candles("short"),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.candidate is not None
    assert decision.candidate.entry_low == pytest.approx(104.0)
    assert decision.candidate.zone_kind == "resistance"


def test_only_flat_levels_mention_the_missing_zone():
    flat = (
        Zone("support", 98.0, 98.0, 5, 0),
        Zone("resistance", 102.0, 102.0, 8, 0),
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=flat),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == NO_TRADE
    assert any("Order Block" in reason or "FVG" in reason for reason in decision.reasons)



def test_a_zone_the_price_left_behind_is_not_an_entry():
    passed = (Zone("resistance", 96.0, 98.0, 5, 0),)  # entirely below the price
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(bias="down", zones=passed),
        flow=flow(ratio=0.75),
        candles_by_interval=trigger_candles("short"),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == NO_TRADE
    assert any("عبور شده" in reason for reason in decision.reasons)


def test_a_short_uses_supply_above_the_price():
    both = (
        Zone("resistance", 96.0, 98.0, 5, 0),  # already passed
        Zone("resistance", 102.0, 104.0, 6, 0),  # supply overhead
        Zone("support", 90.0, 92.0, 8, 0),
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(bias="down", zones=both),
        flow=flow(ratio=0.75),
        candles_by_interval=trigger_candles("short"),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.candidate is not None
    assert decision.candidate.entry_low == pytest.approx(102.0)



def test_targets_say_when_they_are_only_r_multiples():
    with_level = evaluate_up()
    assert with_level.candidate is not None
    assert with_level.candidate.targets_from_levels is True
    assert with_level.candidate.tp1 == pytest.approx(110.0)

    only_demand = (Zone("support", 96.0, 98.0, 5, 0),)
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=only_demand),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    candidate = decision.candidate
    assert candidate is not None
    assert candidate.targets_from_levels is False
    assert candidate.tp1 == pytest.approx(105.0)



def test_the_signal_names_the_timeframe_it_was_measured_on(settings):
    market = type("Market", (), {"fetched_at_ms": 1_000})()
    text = texts.signal_text(evaluate_up(), market, settings)
    assert "1h setup and entry / 5m entry confirmation" in text


def test_a_signal_says_when_the_news_check_was_incomplete(settings):
    market = type("Market", (), {"fetched_at_ms": 1_000})()
    note = "منبع خبری در دسترس نبود (coindesk: HTTP 403)، پس گیت خبر کامل بررسی نشد"
    text = texts.signal_text(evaluate_up(), market, settings, news_note=note)
    assert f"News Check: {note}" in text


def test_the_fee_that_is_configured_is_the_fee_that_is_charged():
    cheap = evaluate_up(fee_rate=0.0002)
    dear = evaluate_up(fee_rate=0.02)
    assert cheap.candidate is not None and dear.candidate is not None
    assert cheap.candidate.net_rr > dear.candidate.net_rr
    assert cheap.status == ACTIVE
    assert dear.status == NO_TRADE


async def test_a_rejected_evaluation_is_kept_for_the_explanation(engine):
    tight = (
        Zone("support", 96.0, 98.0, 5, 0),
        Zone("resistance", 100.5, 101.0, 8, 0),
    )
    decision = evaluate(
        symbol="BTCUSDT",
        picture=picture(zones=tight),
        flow=flow(),
        candles_by_interval=trigger_candles(),
        price=100.0,
        at_ms=1_000,
    )
    assert decision.status == NO_TRADE
    async with create_session_factory(engine)() as session:
        signal_id = await store.insert_signal(session, decision, expires_at_ms=10_000)
        await session.commit()
    assert signal_id is not None
    async with create_session_factory(engine)() as session:
        latest = await store.latest_signal(session, symbol="BTCUSDT")
    assert latest is not None and latest["status"] == NO_TRADE
