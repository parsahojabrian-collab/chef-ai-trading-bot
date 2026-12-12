from __future__ import annotations

import math

import pytest
from sqlalchemy import text

from chef.backtest import Params, paper, run_backtest, store as bt_store
from chef.backtest.engine import evaluate_split, evaluate_trade
from chef.backtest.models import STOP, TIMEOUT, TP, Trade, metrics, split
from chef.bot import texts
from chef.db.engine import create_session_factory
from chef.market.models import Candle
from chef.risk import store as risk_store

NOW = 1_800_000_000_000


def candle(open_: float, high: float, low: float, close: float, *, close_time: int = 1_000, interval: str = "15m") -> Candle:
    return Candle("BTCUSDT", interval, 0, close_time, open_, high, low, close, 10.0, 100.0, 2, True, 0)


def trade(net_r: float) -> Trade:
    return Trade(
        direction="long",
        signal_index=0,
        entry_index=1,
        exit_index=2,
        entry=100.0,
        stop=99.0,
        target=102.0,
        exit_price=102.0 if net_r > 0 else 99.0,
        outcome=TP if net_r > 0 else STOP,
        gross_r=net_r,
        net_r=net_r,
        entry_ms=1,
        exit_ms=2,
    )


def test_a_trade_that_reaches_the_target_is_a_win():
    candles = [candle(100, 101.5, 99.5, 101), candle(101, 102.5, 100.5, 102)]
    outcome, index, price = evaluate_trade(
        candles, entry_index=0, direction="long", entry=100, stop=99, target=102, timeout_bars=5
    )
    assert outcome == TP
    assert index == 1
    assert price == pytest.approx(102)


def test_a_bar_that_touches_both_counts_as_the_stop():
    candles = [candle(100, 102.5, 98.5, 101)]
    outcome, _, price = evaluate_trade(
        candles, entry_index=0, direction="long", entry=100, stop=99, target=102, timeout_bars=5
    )
    assert outcome == STOP
    assert price == pytest.approx(99)


def test_a_trade_that_never_triggers_times_out():
    candles = [candle(100, 101, 99.2, 100.5), candle(100.5, 101, 99.3, 100.8)]
    outcome, _, price = evaluate_trade(
        candles, entry_index=0, direction="long", entry=100, stop=99, target=102, timeout_bars=5
    )
    assert outcome == TIMEOUT
    assert price == pytest.approx(100.8)


def test_metrics_are_computed_from_the_trades():
    result = metrics([trade(2.0), trade(-1.0), trade(-1.0), trade(3.0)])
    assert result.trades == 4
    assert result.wins == 2
    assert result.win_rate == pytest.approx(50.0)
    assert result.profit_factor == pytest.approx(2.5)
    assert result.expectancy_r == pytest.approx(0.75)
    assert result.max_drawdown_r == pytest.approx(2.0)
    assert result.consecutive_losses == 2
    assert result.net_r == pytest.approx(3.0)


def test_an_empty_result_has_no_numbers():
    result = metrics([])
    assert result.trades == 0
    assert result.win_rate is None
    assert result.profit_factor is None


def test_the_split_keeps_time_order():
    trades = [trade(1.0) for _ in range(10)]
    in_sample, out_sample = split(trades, fraction=0.7)
    assert len(in_sample) == 7
    assert len(out_sample) == 3


def test_a_short_sample_is_called_out():
    in_sample, out_sample, notes = evaluate_split([trade(1.0)], min_trades=5)
    assert in_sample.trades + out_sample.trades == 1
    assert any("کمتر از" in note for note in notes)


def test_backtest_enters_after_the_signal_bar():
    prices = [100 + index * 0.2 + 4 * math.sin(index / 6) for index in range(160)]
    candles = [
        candle(price, price + 3, price - 3, price, close_time=index * 3_600_000, interval="1h")
        for index, price in enumerate(prices)
    ]
    trades = run_backtest(candles, params=Params())
    assert trades
    for item in trades:
        assert item.entry_index > item.signal_index
        assert item.exit_index >= item.entry_index
        assert item.net_r != 0


async def test_a_run_and_its_trades_are_stored(engine):
    candidates = [trade(2.0), trade(-1.0), trade(1.5)]
    in_sample, out_sample, notes = evaluate_split(candidates, min_trades=1)
    async with create_session_factory(engine)() as session:
        run_id = await bt_store.insert_run(
            session,
            symbol="BTCUSDT",
            interval="1h",
            version="test",
            params={"stop_atr": 1.0},
            in_sample=in_sample,
            out_sample=out_sample,
            notes=notes,
            status="ENABLED",
            created_at_ms=NOW,
        )
        stored = await bt_store.insert_trades(session, run_id, "BTCUSDT", candidates)
        await session.commit()
        runs = (await session.execute(text("SELECT COUNT(*) FROM backtest_runs"))).scalar_one()
        rows = (await session.execute(text("SELECT COUNT(*) FROM backtest_trades"))).scalar_one()
    assert runs == 1
    assert stored == 3
    assert rows == 3


async def open_position(engine) -> None:
    async with create_session_factory(engine)() as session:
        await session.execute(
            text(
                "INSERT INTO risk_positions (id, telegram_id, symbol, group_name, direction, entry, "
                "stop, quantity, notional, margin, leverage, risk_amount, status, pnl_usd, "
                "opened_at_ms, closed_at_ms) VALUES ('p1', 42, 'BTCUSDT', 'majors', 'long', 100, 99, "
                "50, 5000, 1000, 5, 50, 'OPEN', NULL, :now, NULL)"
            ),
            {"now": NOW - 3_600_000},
        )
        await session.commit()


async def test_paper_closes_a_position_at_its_stop(engine):
    await open_position(engine)
    async with create_session_factory(engine)() as session:
        positions = await risk_store.open_positions(session, 42)
        closed = await paper.close_positions(
            session,
            positions,
            {"BTCUSDT": [candle(100, 100.5, 98.5, 99, close_time=NOW)]},
            now_ms=NOW,
            timeout_ms=48 * 3_600_000,
        )
        await session.commit()
        status = (await session.execute(text("SELECT status FROM risk_positions"))).scalar_one()
        stats = await paper.performance(session, 42)
    assert closed and closed[0]["outcome"] == "STOP"
    assert closed[0]["pnl_usd"] == pytest.approx(-50.0)
    assert status == "CLOSED"
    assert stats["trades"] == 1
    assert stats["wins"] == 0
    assert stats["net_pnl"] == pytest.approx(-50.0)


def test_backtest_text_carries_the_honest_notes():
    text = texts.backtest_text(
        symbol="BTCUSDT",
        interval="1h",
        params=Params(),
        in_sample=metrics([trade(1.0), trade(-1.0)]),
        out_sample=metrics([trade(2.0)]),
        notes=["نمونه بیرون‌زمانی کوچک است"],
        status="ENABLED",
        candles=500,
    )
    assert "بیرون‌زمانی" in text
    assert "بدون Lookahead" in text
    assert "Survivorship" in text
    assert "فاندینگ" in text


def test_performance_text_never_hides_losses():
    stats = {
        "trades": 4,
        "wins": 1,
        "win_rate": 25.0,
        "profit_factor": 0.5,
        "expectancy_r": -0.2,
        "average_r": -0.2,
        "net_pnl": -40.0,
        "max_drawdown": 60.0,
        "consecutive_losses": 3,
        "average_risk": 50.0,
    }
    text = texts.performance_text(stats)
    assert "25.0٪" in text
    assert "-40.00" in text
    assert "بازنده‌ای حذف نشده" in text


def test_paper_text_is_honest_when_nothing_closed():
    assert "بسته نشد" in texts.paper_text([])
