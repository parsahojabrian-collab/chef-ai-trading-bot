"""The conversation, remembered per user, so a follow-up keeps its subject."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession


async def remember(
    session: AsyncSession,
    telegram_id: int,
    *,
    role: str,
    text: str,
    at_ms: int,
    intent: str | None = None,
    symbol: str | None = None,
) -> None:
    await session.execute(
        sql_text(
            "INSERT INTO analyst_messages (id, telegram_id, role, text, intent, symbol, "
            "created_at_ms) VALUES (:id, :telegram_id, :role, :text, :intent, :symbol, :at)"
        ),
        {
            "id": uuid.uuid4().hex,
            "telegram_id": telegram_id,
            "role": role,
            "text": text[:2000],
            "intent": intent,
            "symbol": symbol,
            "at": at_ms,
        },
    )


async def recent(session: AsyncSession, telegram_id: int, *, limit: int = 12) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            sql_text(
                "SELECT role, text, intent, symbol, created_at_ms FROM analyst_messages "
                "WHERE telegram_id = :id ORDER BY created_at_ms DESC LIMIT :limit"
            ),
            {"id": telegram_id, "limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in reversed(rows)]


async def last_symbol(session: AsyncSession, telegram_id: int) -> str | None:
    """The symbol the user last talked about, used only when the new message has none."""
    value = (
        await session.execute(
            sql_text(
                "SELECT symbol FROM analyst_messages WHERE telegram_id = :id AND symbol IS NOT NULL "
                "ORDER BY created_at_ms DESC LIMIT 1"
            ),
            {"id": telegram_id},
        )
    ).scalar_one_or_none()
    return None if value is None else str(value)


async def trim(session: AsyncSession, telegram_id: int, *, keep: int) -> int:
    """Old turns are dropped so one chat cannot grow without a limit."""
    result = await session.execute(
        sql_text(
            "DELETE FROM analyst_messages WHERE telegram_id = :id AND id NOT IN ("
            "SELECT id FROM analyst_messages WHERE telegram_id = :id "
            "ORDER BY created_at_ms DESC LIMIT :keep)"
        ),
        {"id": telegram_id, "keep": max(keep, 2)},
    )
    return int(result.rowcount or 0)


async def clear(session: AsyncSession, telegram_id: int) -> int:
    result = await session.execute(
        sql_text("DELETE FROM analyst_messages WHERE telegram_id = :id"), {"id": telegram_id}
    )
    return int(result.rowcount or 0)
