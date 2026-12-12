"""A conservative, look-ahead-free backtest of one documented setup version."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from chef.analysis import indicators
from chef.backtest.models import STOP, TIMEOUT, TP, Metrics, Trade, metrics, split
from chef.market.models import Candle

logger = logging.getLogger(__name__)

STRATEGY_VERSION = "chef-setup-v1"
FAST = 20
SLOW = 50
ATR_PERIOD = 14
STOP_ATR = 1.0
REWARD_R = 2.0
TIMEOUT_BARS = 24
WARMUP = SLOW + ATR_PERIOD


@dataclass(frozen=True, slots=True)
class Params:
    version: str = STRATEGY_VERSION
    stop_atr: float = STOP_ATR
    reward_r: float = REWARD_R
    timeout_bars: int = TIMEOUT_BARS
    fee_pct: float = 0.05
    slippage_pct: float = 0.03


def evaluate_trade(
    candles: Sequence[Candle],
    *,
    entry_index: int,
    direction: str,
    entry: float,
    stop: float,
    target: float,
    timeout_bars: int,
) -> tuple[str, int, float]:
    """Walk forward from the entry bar; a bar that touches both counts as the stop."""
    risk = abs(entry - stop)
    last = min(entry_index + timeout_bars, len(candles) - 1)
    for index in range(entry_index, last + 1):
        candle = candles[index]
        if direction == "long":
            if candle.low <= stop:
                return STOP, index, stop
            if candle.high >= target:
                return TP, index, target
        else:
            if candle.high >= stop:
                return STOP, index, stop
            if candle.low <= target:
                return TP, index, target
    exit_price = candles[last].close
    return TIMEOUT, last, exit_price if risk > 0 else candles[last].close


def run_backtest(
    candles: Sequence[Candle], *, params: Params | None = None
) -> list[Trade]:
    """Entry on the next bar's open after a closed signal bar; no future data is used."""
    settings = params or Params()
    ordered = sorted(candles, key=lambda candle: candle.open_time_ms)
    closes = [candle.close for candle in ordered]
    fast = indicators.ema(closes, FAST)
    slow = indicators.ema(closes, SLOW)
    atr = indicators.atr(ordered, ATR_PERIOD)
    trades: list[Trade] = []
    index = WARMUP
    while index < len(ordered) - 1:
        fast_value, slow_value, atr_value = fast[index], slow[index], atr[index]
        if fast_value is None or slow_value is None or atr_value in (None, 0):
            index += 1
            continue
        candle = ordered[index]
        direction = ""
        if fast_value > slow_value and candle.low <= fast_value <= candle.high:
            direction = "long"
        elif fast_value < slow_value and candle.low <= fast_value <= candle.high:
            direction = "short"
        if not direction:
            index += 1
            continue

        entry_candle = ordered[index + 1]
        slip = settings.slippage_pct / 100
        entry = (
            entry_candle.open * (1 + slip) if direction == "long" else entry_candle.open * (1 - slip)
        )
        stop = entry - settings.stop_atr * atr_value if direction == "long" else entry + settings.stop_atr * atr_value
        target = entry + settings.reward_r * (entry - stop) if direction == "long" else entry - settings.reward_r * (stop - entry)
        outcome, exit_index, exit_price = evaluate_trade(
            ordered,
            entry_index=index + 1,
            direction=direction,
            entry=entry,
            stop=stop,
            target=target,
            timeout_bars=settings.timeout_bars,
        )
        risk = abs(entry - stop)
        costs = entry * (settings.fee_pct / 100 * 2 + settings.slippage_pct / 100)
        gross = (exit_price - entry) / risk if direction == "long" else (entry - exit_price) / risk
        trades.append(
            Trade(
                direction=direction,
                signal_index=index,
                entry_index=index + 1,
                exit_index=exit_index,
                entry=entry,
                stop=stop,
                target=target,
                exit_price=exit_price,
                outcome=outcome,
                gross_r=gross,
                net_r=gross - costs / risk,
                entry_ms=entry_candle.close_time_ms,
                exit_ms=ordered[exit_index].close_time_ms,
            )
        )
        index = max(exit_index + 1, index + 1)
    return trades


def evaluate_split(
    trades: list[Trade], *, fraction: float = 0.7, min_trades: int = 5
) -> tuple[Metrics, Metrics, list[str]]:
    notes: list[str] = []
    in_sample, out_sample = split(trades, fraction=fraction)
    if len(in_sample) < min_trades:
        notes.append(f"نمونه درون‌زمانی کمتر از {min_trades} معامله است ({len(in_sample)})")
    if len(out_sample) < min_trades:
        notes.append(f"نمونه بیرون‌زمانی کمتر از {min_trades} معامله است ({len(out_sample)})")
    return metrics(in_sample), metrics(out_sample), notes


class BacktestEngine:
    """Keeps the last run, so /status reports this engine only while it really ran."""

    def __init__(self) -> None:
        self._last_at_ms: int | None = None
        self._last_error: str | None = None

    def run(self, candles: Sequence[Candle], *, params: Params | None = None) -> list[Trade]:
        try:
            trades = run_backtest(candles, params=params)
        except Exception as exc:
            self._last_error = f"{type(exc).__name__}: {exc}"
            raise
        self._last_at_ms = candles[-1].close_time_ms if candles else None
        self._last_error = None
        return trades

    def status(self) -> dict[str, Any]:
        return {
            "ok": self._last_error is None and self._last_at_ms is not None,
            "last_at_ms": self._last_at_ms,
            "last_error": self._last_error,
        }
