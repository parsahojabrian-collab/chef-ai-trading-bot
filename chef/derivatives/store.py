"""Storage for derivatives readings and open interest history."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from chef.derivatives.models import DerivativesSnapshot, OpenInterestPoint


async def insert_snapshot(session: AsyncSession, snapshot: DerivativesSnapshot) -> None:
    changes = snapshot.oi_change_pct
    await session.execute(
        text(
            "INSERT INTO derivatives_snapshots (id, symbol, open_interest, oi_change_1h, oi_change_4h, "
            "oi_change_24h, funding_rate, funding_time_ms, taker_ratio, taker_buy, taker_sell, cvd, "
            "cvd_change, bid_liquidity, ask_liquidity, book_imbalance, spread_pct, fetched_at_ms) "
            "VALUES (:id, :symbol, :open_interest, :oi_change_1h, :oi_change_4h, :oi_change_24h, "
            ":funding_rate, :funding_time_ms, :taker_ratio, :taker_buy, :taker_sell, :cvd, :cvd_change, "
            ":bid_liquidity, :ask_liquidity, :book_imbalance, :spread_pct, :fetched_at_ms)"
        ),
        {
            "id": uuid.uuid4().hex,
            "symbol": snapshot.symbol,
            "open_interest": snapshot.open_interest,
            "oi_change_1h": changes.get("1h"),
            "oi_change_4h": changes.get("4h"),
            "oi_change_24h": changes.get("24h"),
            "funding_rate": snapshot.funding_rate,
            "funding_time_ms": snapshot.funding_time_ms,
            "taker_ratio": snapshot.taker_buy_sell_ratio,
            "taker_buy": snapshot.taker_buy_volume,
            "taker_sell": snapshot.taker_sell_volume,
            "cvd": snapshot.cvd,
            "cvd_change": snapshot.cvd_change,
            "bid_liquidity": snapshot.bid_liquidity,
            "ask_liquidity": snapshot.ask_liquidity,
            "book_imbalance": snapshot.book_imbalance,
            "spread_pct": snapshot.spread_pct,
            "fetched_at_ms": snapshot.fetched_at_ms,
        },
    )


async def upsert_open_interest(
    session: AsyncSession,
    *,
    symbol: str,
    period: str,
    points: Iterable[OpenInterestPoint],
    fetched_at_ms: int,
) -> int:
    rows: list[Mapping[str, object]] = [
        {
            "symbol": symbol,
            "period": period,
            "time_ms": point.time_ms,
            "value": point.value,
            "value_usdt": point.value_usdt,
            "fetched_at_ms": fetched_at_ms,
        }
        for point in points
    ]
    if rows:
        await session.execute(
            text(
                "INSERT INTO open_interest_points (symbol, period, time_ms, value, value_usdt, "
                "fetched_at_ms) VALUES (:symbol, :period, :time_ms, :value, :value_usdt, "
                ":fetched_at_ms) ON CONFLICT (symbol, period, time_ms) DO UPDATE SET "
                "value = :value, value_usdt = :value_usdt, fetched_at_ms = :fetched_at_ms"
            ),
            rows,
        )
    return len(rows)
