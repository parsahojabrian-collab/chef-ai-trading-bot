"""Storage for news items, so the same headline is never reported twice."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from chef.news.models import NewsItem


def item_id(source: str, link: str, title: str) -> str:
    return hashlib.sha1(f"{source}|{link}|{title}".encode("utf-8")).hexdigest()


async def upsert_items(session: AsyncSession, items: Iterable[NewsItem], *, fetched_at_ms: int) -> int:
    rows: list[dict[str, Any]] = [
        {
            "id": item.id,
            "source": item.source,
            "kind": item.kind,
            "title": item.title,
            "link": item.link,
            "published_at_ms": item.published_at_ms,
            "event_at_ms": item.event_at_ms,
            "reliability": item.reliability,
            "affected": ",".join(item.affected),
            "effect": item.effect,
            "relevance": item.relevance,
            "fetched_at_ms": fetched_at_ms,
        }
        for item in items
    ]
    if rows:
        await session.execute(
            text(
                "INSERT INTO news_items (id, source, kind, title, link, published_at_ms, "
                "event_at_ms, reliability, affected, effect, relevance, fetched_at_ms) VALUES "
                "(:id, :source, :kind, :title, :link, :published_at_ms, :event_at_ms, :reliability, "
                ":affected, :effect, :relevance, :fetched_at_ms) ON CONFLICT (id) DO UPDATE SET "
                "source = :source, kind = :kind, title = :title, published_at_ms = :published_at_ms, "
                "event_at_ms = :event_at_ms, reliability = :reliability, affected = :affected, "
                "effect = :effect, relevance = :relevance, fetched_at_ms = :fetched_at_ms"
            ),
            rows,
        )
    return len(rows)


async def latest(
    session: AsyncSession,
    *,
    since_ms: int,
    symbol: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    query = (
        "SELECT source, kind, title, link, published_at_ms, event_at_ms, reliability, affected, "
        "effect, relevance FROM news_items WHERE published_at_ms >= :since"
    )
    params: dict[str, Any] = {"since": since_ms, "limit": limit}
    if symbol:
        query += " AND affected LIKE :symbol"
        params["symbol"] = f"%{symbol.upper()}%"
    query += " ORDER BY published_at_ms DESC LIMIT :limit"
    rows = (await session.execute(text(query), params)).mappings().all()
    return [dict(row) for row in rows]
