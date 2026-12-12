"""Paper trading: close the recorded positions from candles and measure the result."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from chef.market.models import Candle
from chef.risk import store as risk_store

REWARD_R = 2.0


async def close_positions(
    session: AsyncSession,
    positions: Sequence[Mapping[str, Any]],
    candles_by_symbol: Mapping[str, Sequence[Candle]],
    *,
    now_ms: int,
    timeout_ms: int,
) -> list[dict[str, Any]]:
    """A bar that touches both the stop and the target counts as the stop."""
    closed: list[dict[str, Any]] = []
    for position in positions:
        candles = [
            candle
            for candle in candles_by_symbol.get(str(position["symbol"]), [])
            if candle.close_time_ms > int(position["opened_at_ms"])
        ]
        if not candles:
            continue
        long = str(position["direction"]) == "long"
        stop = float(position["stop"])
        target = float(position["entry"]) + (
            REWARD_R * (float(position["entry"]) - stop)
            if long
            else REWARD_R * (stop - float(position["entry"])) * -1
        )
        risk_amount = float(position["risk_amount"])
        outcome: str | None = None
        pnl = 0.0
        for candle in candles:
            stop_hit = candle.low <= stop if long else candle.high >= stop
            if stop_hit:
                outcome, pnl = "STOP", -risk_amount
                break
            target_hit = candle.high >= target if long else candle.low <= target
            if target_hit:
                outcome, pnl = "TP1", risk_amount * REWARD_R
                break
        if outcome is None:
            if now_ms - int(position["opened_at_ms"]) < timeout_ms:
                continue
            exit_price = candles[-1].close
            difference = exit_price - float(position["entry"]) if long else float(position["entry"]) - exit_price
            risk = abs(float(position["entry"]) - stop)
            outcome = "TIMEOUT"
            pnl = (difference / risk) * risk_amount if risk > 0 else 0.0
        await risk_store.close_position(
            session, str(position["id"]), pnl=pnl, closed_at_ms=now_ms
        )
        closed.append(
            {
                "id": position["id"],
                "symbol": position["symbol"],
                "direction": position["direction"],
                "outcome": outcome,
                "pnl_usd": pnl,
                "risk_amount": risk_amount,
                "net_r": pnl / risk_amount if risk_amount else 0.0,
            }
        )
    return closed


async def performance(session: AsyncSession, telegram_id: int) -> dict[str, Any]:
    rows = await risk_store.closed_positions(session, telegram_id, limit=500)
    if not rows:
        return {"trades": 0}
    results = [float(row["pnl_usd"]) for row in rows]
    wins = [value for value in results if value > 0]
    losses = [value for value in results if value <= 0]
    equity = peak = drawdown = 0.0
    streak = worst = 0
    for value in reversed(results):
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        streak = streak + 1 if value <= 0 else 0
        worst = max(worst, streak)
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    risks = [float(row["risk_amount"]) for row in rows if row["risk_amount"]]
    net_r = [float(row["pnl_usd"]) / float(row["risk_amount"]) for row in rows if row["risk_amount"]]
    return {
        "trades": len(results),
        "wins": len(wins),
        "win_rate": len(wins) / len(results) * 100,
        "profit_factor": None if gross_loss == 0 else gross_win / gross_loss,
        "expectancy_r": sum(net_r) / len(net_r) if net_r else None,
        "average_r": sum(net_r) / len(net_r) if net_r else None,
        "net_pnl": sum(results),
        "max_drawdown": drawdown,
        "consecutive_losses": worst,
        "average_risk": sum(risks) / len(risks) if risks else None,
    }
