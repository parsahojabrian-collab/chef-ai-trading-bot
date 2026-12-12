"""Positions and the limits that come from them."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from chef.risk.models import PositionPlan


async def open_count(session: AsyncSession, telegram_id: int) -> int:
    return int(
        (
            await session.execute(
                text("SELECT COUNT(*) FROM risk_positions WHERE telegram_id = :id AND status = 'OPEN'"),
                {"id": telegram_id},
            )
        ).scalar_one()
    )


async def group_open_count(session: AsyncSession, telegram_id: int, group: str) -> int:
    return int(
        (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM risk_positions WHERE telegram_id = :id "
                    "AND group_name = :group AND status = 'OPEN'"
                ),
                {"id": telegram_id, "group": group},
            )
        ).scalar_one()
    )


async def symbol_open_count(session: AsyncSession, telegram_id: int, symbol: str) -> int:
    return int(
        (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM risk_positions WHERE telegram_id = :id "
                    "AND symbol = :symbol AND status = 'OPEN'"
                ),
                {"id": telegram_id, "symbol": symbol.upper()},
            )
        ).scalar_one()
    )


async def daily_loss_usd(session: AsyncSession, telegram_id: int, *, since_ms: int) -> float:
    """Realised loss since the start of the day; nothing is assumed to be a loss."""
    value = (
        await session.execute(
            text(
                "SELECT COALESCE(SUM(pnl_usd), 0) FROM risk_positions WHERE telegram_id = :id "
                "AND status = 'CLOSED' AND closed_at_ms >= :since AND pnl_usd < 0"
            ),
            {"id": telegram_id, "since": since_ms},
        )
    ).scalar_one()
    return abs(float(value))


async def last_closed(session: AsyncSession, telegram_id: int) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                "SELECT pnl_usd, closed_at_ms FROM risk_positions WHERE telegram_id = :id "
                "AND status = 'CLOSED' ORDER BY closed_at_ms DESC LIMIT 1"
            ),
            {"id": telegram_id},
        )
    ).mappings().first()
    return dict(row) if row else None


async def insert_position(
    session: AsyncSession,
    telegram_id: int,
    plan: PositionPlan,
    *,
    signal_id: str | None,
    group: str,
    opened_at_ms: int,
) -> str:
    position_id = uuid.uuid4().hex
    await session.execute(
        text(
            "INSERT INTO risk_positions (id, telegram_id, signal_id, symbol, group_name, direction, "
            "entry, stop, tp1, quantity, notional, margin, leverage, risk_amount, status, "
            "pnl_usd, opened_at_ms, closed_at_ms) VALUES (:id, :telegram_id, :signal_id, :symbol, "
            ":group_name, :direction, :entry, :stop, :tp1, :quantity, :notional, :margin, :leverage, "
            ":risk_amount, 'OPEN', NULL, :opened_at_ms, NULL)"
        ),
        {
            "id": position_id,
            "telegram_id": telegram_id,
            "signal_id": signal_id,
            "symbol": plan.symbol,
            "group_name": group,
            "direction": plan.direction,
            "entry": plan.entry,
            "stop": plan.stop,
            "tp1": plan.tp1,
            "quantity": plan.quantity,
            "notional": plan.notional,
            "margin": plan.margin,
            "leverage": plan.leverage,
            "risk_amount": plan.risk_amount,
            "opened_at_ms": opened_at_ms,
        },
    )
    return position_id


async def open_positions(session: AsyncSession, telegram_id: int) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                "SELECT id, symbol, direction, entry, stop, quantity, notional, margin, leverage, "
                "risk_amount, opened_at_ms FROM risk_positions WHERE telegram_id = :id AND status = 'OPEN' "
                "ORDER BY opened_at_ms DESC"
            ),
            {"id": telegram_id},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


def summarise(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "count": len(rows),
        "notional": sum(float(row["notional"]) for row in rows),
        "risk": sum(float(row["risk_amount"]) for row in rows) if rows else 0.0,
    }



async def close_position(
    session: AsyncSession, position_id: str, *, pnl: float, closed_at_ms: int
) -> None:
    await session.execute(
        text(
            "UPDATE risk_positions SET status = 'CLOSED', pnl_usd = :pnl, closed_at_ms = :closed "
            "WHERE id = :id AND status = 'OPEN'"
        ),
        {"pnl": pnl, "closed": closed_at_ms, "id": position_id},
    )


async def closed_positions(
    session: AsyncSession, telegram_id: int, *, limit: int = 500
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                "SELECT id, symbol, direction, entry, stop, risk_amount, pnl_usd, opened_at_ms, "
                "closed_at_ms FROM risk_positions WHERE telegram_id = :id AND status = 'CLOSED' "
                "ORDER BY closed_at_ms DESC LIMIT :limit"
            ),
            {"id": telegram_id, "limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in rows]
