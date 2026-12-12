"""Backtest records and metrics. Every number comes from recorded trades."""

from __future__ import annotations

from dataclasses import dataclass

TP = "TP"
STOP = "STOP"
TIMEOUT = "TIMEOUT"


@dataclass(frozen=True, slots=True)
class Trade:
    direction: str
    signal_index: int
    entry_index: int
    exit_index: int
    entry: float
    stop: float
    target: float
    exit_price: float
    outcome: str
    gross_r: float
    net_r: float
    entry_ms: int
    exit_ms: int


@dataclass(frozen=True, slots=True)
class Metrics:
    trades: int
    wins: int
    win_rate: float | None
    profit_factor: float | None
    expectancy_r: float | None
    average_r: float | None
    max_drawdown_r: float | None
    consecutive_losses: int | None
    net_r: float | None
    sharpe: float | None


def metrics(trades: list[Trade]) -> Metrics:
    if not trades:
        return Metrics(0, 0, None, None, None, None, None, None, None, None)
    results = [trade.net_r for trade in trades]
    wins = [value for value in results if value > 0]
    losses = [value for value in results if value <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = None if gross_loss == 0 else gross_win / gross_loss
    equity = 0.0
    peak = 0.0
    drawdown = 0.0
    streak = 0
    worst_streak = 0
    for value in results:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        streak = streak + 1 if value <= 0 else 0
        worst_streak = max(worst_streak, streak)
    sharpe = None
    if len(results) >= 30:
        mean = sum(results) / len(results)
        variance = sum((value - mean) ** 2 for value in results) / (len(results) - 1)
        if variance > 0:
            sharpe = mean / (variance ** 0.5)
    return Metrics(
        trades=len(results),
        wins=len(wins),
        win_rate=len(wins) / len(results) * 100,
        profit_factor=profit_factor,
        expectancy_r=sum(results) / len(results),
        average_r=sum(results) / len(results),
        max_drawdown_r=drawdown,
        consecutive_losses=worst_streak,
        net_r=sum(results),
        sharpe=sharpe,
    )


def split(trades: list[Trade], *, fraction: float = 0.7) -> tuple[list[Trade], list[Trade]]:
    """In-sample first, out-of-sample last; the split never reorders time."""
    if not trades:
        return [], []
    cut = int(len(trades) * fraction)
    return trades[:cut], trades[cut:]
