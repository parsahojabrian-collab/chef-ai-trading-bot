"""Storage for backtest runs and their trades."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from chef.backtest.models import Metrics, Trade


async def insert_run(
    session: AsyncSession,
    *,
    symbol: str,
    interval: str,
    version: str,
    params: dict[str, Any],
    in_sample: Metrics,
    out_sample: Metrics,
    notes: Sequence[str],
    status: str,
    created_at_ms: int,
) -> str:
    run_id = uuid.uuid4().hex
    await session.execute(
        text(
            "INSERT INTO backtest_runs (id, symbol, interval, strategy_version, params, in_sample, "
            "out_sample, notes, status, created_at_ms) VALUES (:id, :symbol, :interval, :version, "
            ":params, :in_sample, :out_sample, :notes, :status, :created_at_ms)"
        ),
        {
            "id": run_id,
            "symbol": symbol.upper(),
            "interval": interval,
            "version": version,
            "params": json.dumps(params),
            "in_sample": json.dumps(_metrics_dict(in_sample)),
            "out_sample": json.dumps(_metrics_dict(out_sample)),
            "notes": " | ".join(notes),
            "status": status,
            "created_at_ms": created_at_ms,
        },
    )
    return run_id


async def insert_trades(
    session: AsyncSession, run_id: str, symbol: str, trades: Iterable[Trade]
) -> int:
    rows = [
        {
            "id": uuid.uuid4().hex,
            "run_id": run_id,
            "symbol": symbol.upper(),
            "direction": trade.direction,
            "entry_ms": trade.entry_ms,
            "exit_ms": trade.exit_ms,
            "entry": trade.entry,
            "stop": trade.stop,
            "target": trade.target,
            "exit_price": trade.exit_price,
            "outcome": trade.outcome,
            "gross_r": trade.gross_r,
            "net_r": trade.net_r,
        }
        for trade in trades
    ]
    if rows:
        await session.execute(
            text(
                "INSERT INTO backtest_trades (id, run_id, symbol, direction, entry_ms, exit_ms, entry, "
                "stop, target, exit_price, outcome, gross_r, net_r) VALUES (:id, :run_id, :symbol, "
                ":direction, :entry_ms, :exit_ms, :entry, :stop, :target, :exit_price, :outcome, "
                ":gross_r, :net_r)"
            ),
            rows,
        )
    return len(rows)


def _metrics_dict(value: Metrics) -> dict[str, Any]:
    return {
        "trades": value.trades,
        "wins": value.wins,
        "win_rate": value.win_rate,
        "profit_factor": value.profit_factor,
        "expectancy_r": value.expectancy_r,
        "average_r": value.average_r,
        "max_drawdown_r": value.max_drawdown_r,
        "consecutive_losses": value.consecutive_losses,
        "net_r": value.net_r,
        "sharpe": value.sharpe,
    }
