"""News service: fetch the public feeds, keep them fresh and gate trading around events."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chef.news import feeds, models, store
from chef.news.models import ETF_FLOWS_UNAVAILABLE, HIGH_IMPACT, KIND_LABELS, TOKEN_UNLOCKS_UNAVAILABLE

logger = logging.getLogger(__name__)

SOURCES: tuple[tuple[str, str, str, str], ...] = (
    ("fed", feeds.FED_URL, "بالا", "feed"),
    ("cpi", feeds.CPI_URL, "بالا", "feed"),
    ("nfp", feeds.NFP_URL, "بالا", "feed"),
    ("coindesk", feeds.COINDESK_URL, "متوسط", "feed"),
    ("cointelegraph", feeds.COINTELEGRAPH_URL, "متوسط", "feed"),
    ("binance", feeds.BINANCE_URL, "بالا", "binance"),
    ("gdelt", feeds.GDELT_URL, "پایین", "gdelt"),
)


class NewsService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        max_age_hours: int = 72,
        event_window_minutes: int = 90,
        timeout_seconds: float = 10.0,
        proxy: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._max_age_ms = max_age_hours * 3_600_000
        self._event_window_ms = event_window_minutes * 60_000
        self._http = httpx.AsyncClient(
            timeout=timeout_seconds,
            proxy=proxy or None,
            headers={"User-Agent": "CHEF-AI/0.1 (market analysis bot)"},
        )
        self._last_at_ms: int | None = None
        self._last_error: str | None = None
        self._last_sources: tuple[str, ...] = ()

    async def refresh(self, *, now_ms: int) -> tuple[list[models.NewsItem], list[str]]:
        """Fetch every source; a dead source is named, never replaced with an old item."""
        items: list[models.NewsItem] = []
        failures: list[str] = []
        for key, url, reliability, parser in SOURCES:
            try:
                if parser == "feed":
                    parsed = feeds.parse_feed(await feeds.fetch_text(self._http, url))
                elif parser == "binance":
                    parsed = feeds.parse_binance_announcements(await feeds.fetch_json(self._http, url))
                else:
                    parsed = feeds.parse_gdelt(await feeds.fetch_json(self._http, url))
            except feeds.NewsError as exc:
                failures.append(f"{key}: {exc}")
                logger.warning("news source %s failed: %s", key, exc)
                continue
            except Exception as exc:
                failures.append(f"{key}: {type(exc).__name__}")
                logger.exception("news source %s failed", key)
                continue

            for raw in parsed:
                if raw.published_ms > now_ms + 3_600_000:
                    continue
                if now_ms - raw.published_ms > self._max_age_ms:
                    continue
                kind = models.classify(raw.title)
                items.append(
                    models.NewsItem(
                        id=store.item_id(key, raw.link, raw.title),
                        source=key,
                        kind=kind,
                        title=raw.title,
                        link=raw.link,
                        published_at_ms=raw.published_ms,
                        reliability=reliability,
                        affected=models.affected_symbols(raw.title),
                        effect=models.EFFECTS.get(kind, ""),
                        relevance=0.5,
                    )
                )

        async with self._session_factory() as session:
            await store.upsert_items(session, items, fetched_at_ms=now_ms)
            await session.commit()

        self._last_sources = tuple(sorted({item.source for item in items}))
        self._last_at_ms = now_ms
        self._last_error = None if items else "هیچ خبر تازه‌ای از منابع نیامد"
        return items, failures

    async def latest(
        self, *, now_ms: int, symbol: str | None = None, limit: int = 10
    ) -> list[dict[str, Any]]:
        async with self._session_factory() as session:
            return await store.latest(
                session, since_ms=now_ms - self._max_age_ms, symbol=symbol, limit=limit
            )

    async def gate(self, *, now_ms: int) -> list[str]:
        rows = await self.latest(now_ms=now_ms, limit=50)
        reasons: list[str] = []
        for row in rows:
            age = now_ms - int(row["published_at_ms"])
            if age < 0 or age > self._event_window_ms:
                continue
            kind = str(row["kind"])
            trusted = row["reliability"] == "بالا"
            if kind in HIGH_IMPACT and trusted:
                reasons.append(
                    f"{KIND_LABELS[kind]} تازه منتشر شده؛ تا آرام شدن نوسان معامله نکن"
                )
            if kind == "hack" and trusted:
                reasons.append("خبر هک یا اکسپلویت از منبع رسمی؛ شرایط نامشخص است")
        return reasons[:3]

    async def check(self, *, now_ms: int) -> tuple[tuple[str, ...], str | None]:
        """Refresh, then the gate reasons; a feed that failed is a note, never a silent pass."""
        _, failures = await self.refresh(now_ms=now_ms)
        reasons = tuple(await self.gate(now_ms=now_ms))
        if not failures:
            return reasons, None
        named = "؛ ".join(failures[:3])
        return reasons, f"منبع خبری در دسترس نبود ({named})، پس گیت خبر کامل بررسی نشد"

    def unavailable_notes(self) -> tuple[str, str]:
        return ETF_FLOWS_UNAVAILABLE, TOKEN_UNLOCKS_UNAVAILABLE

    def status(self) -> dict[str, Any]:
        return {
            "ok": self._last_error is None and self._last_at_ms is not None,
            "last_at_ms": self._last_at_ms,
            "last_error": self._last_error,
            "sources": self._last_sources,
        }

    async def close(self) -> None:
        await self._http.aclose()
