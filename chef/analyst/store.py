"""Aggregates for the daily and weekly report, read from the recorded rows only."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def signal_counts(session: AsyncSession, *, since_ms: int) -> dict[str, int]:
    rows = (
        await session.execute(
            text(
                "SELECT status, COUNT(*) AS total FROM signals WHERE created_at_ms >= :since "
                "GROUP BY status"
            ),
            {"since": since_ms},
        )
    ).mappings().all()
    return {str(row["status"]): int(row["total"]) for row in rows}


async def position_counts(session: AsyncSession, *, since_ms: int) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                "SELECT COUNT(*) AS trades, "
                "COALESCE(SUM(CASE WHEN pnl_usd > 0 THEN 1 ELSE 0 END), 0) AS wins, "
                "COALESCE(SUM(pnl_usd), 0) AS pnl FROM risk_positions "
                "WHERE status = 'CLOSED' AND closed_at_ms >= :since"
            ),
            {"since": since_ms},
        )
    ).mappings().first()
    if row is None:
        return {"trades": 0, "wins": 0, "pnl": 0.0}
    return {
        "trades": int(row["trades"]),
        "wins": int(row["wins"]),
        "pnl": float(row["pnl"]),
    }


async def alert_counts(session: AsyncSession, *, since_ms: int) -> dict[str, int]:
    rows = (
        await session.execute(
            text(
                "SELECT kind, COUNT(*) AS total FROM scanner_alerts WHERE created_at_ms >= :since "
                "GROUP BY kind"
            ),
            {"since": since_ms},
        )
    ).mappings().all()
    return {str(row["kind"]): int(row["total"]) for row in rows}
