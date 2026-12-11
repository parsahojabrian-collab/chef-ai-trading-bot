"""Persistence for market data. Times are epoch milliseconds, which both databases store exactly."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from chef.market.models import Candle, MarketSnapshot, SymbolInfo

CANDLE_UPSERT = text(
    "INSERT INTO market_candles (symbol, interval, open_time_ms, close_time_ms, open, high, low, close, "
    "volume, quote_volume, trades, closed, fetched_at_ms) VALUES (:symbol, :interval, :open_time_ms, "
    ":close_time_ms, :open, :high, :low, :close, :volume, :quote_volume, :trades, :closed, :fetched_at_ms) "
    "ON CONFLICT (symbol, interval, open_time_ms) DO UPDATE SET close_time_ms = :close_time_ms, "
    "open = :open, high = :high, low = :low, close = :close, volume = :volume, "
    "quote_volume = :quote_volume, trades = :trades, closed = :closed, fetched_at_ms = :fetched_at_ms"
)


async def upsert_candles(session: AsyncSession, candles: Iterable[Candle]) -> int:
    rows = [
        {
            "symbol": candle.symbol,
            "interval": candle.interval,
            "open_time_ms": candle.open_time_ms,
            "close_time_ms": candle.close_time_ms,
            "open": candle.open,
            "high": candle.high,
            "low": candle.low,
            "close": candle.close,
            "volume": candle.volume,
            "quote_volume": candle.quote_volume,
            "trades": candle.trades,
            "closed": candle.closed,
            "fetched_at_ms": candle.fetched_at_ms,
        }
        for candle in candles
    ]
    if rows:
        await session.execute(CANDLE_UPSERT, rows)
    return len(rows)


async def recent_candles(
    session: AsyncSession, *, symbol: str, interval: str, limit: int = 50
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                "SELECT open_time_ms, close_time_ms, open, high, low, close, volume, closed, fetched_at_ms "
                "FROM market_candles WHERE symbol = :symbol AND interval = :interval "
                "ORDER BY open_time_ms DESC LIMIT :limit"
            ),
            {"symbol": symbol.upper(), "interval": interval, "limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in reversed(rows)]


async def insert_snapshot(session: AsyncSession, snapshot: MarketSnapshot) -> None:
    await session.execute(
        text(
            "INSERT INTO market_snapshots (id, symbol, mark_price, index_price, last_price, "
            "price_change_pct_24h, quote_volume_24h, funding_rate, next_funding_time_ms, open_interest, "
            "bid, ask, spread_pct, fetched_at_ms) VALUES (:id, :symbol, :mark_price, :index_price, "
            ":last_price, :price_change_pct_24h, :quote_volume_24h, :funding_rate, :next_funding_time_ms, "
            ":open_interest, :bid, :ask, :spread_pct, :fetched_at_ms)"
        ),
        {
            "id": uuid.uuid4().hex,
            "symbol": snapshot.symbol,
            "mark_price": snapshot.mark_price,
            "index_price": snapshot.index_price,
            "last_price": snapshot.last_price,
            "price_change_pct_24h": snapshot.price_change_pct_24h,
            "quote_volume_24h": snapshot.quote_volume_24h,
            "funding_rate": snapshot.funding_rate,
            "next_funding_time_ms": snapshot.next_funding_time_ms,
            "open_interest": snapshot.open_interest,
            "bid": snapshot.bid,
            "ask": snapshot.ask,
            "spread_pct": snapshot.spread_pct,
            "fetched_at_ms": snapshot.fetched_at_ms,
        },
    )


async def upsert_symbols(session: AsyncSession, symbols: Iterable[SymbolInfo], *, fetched_at_ms: int) -> int:
    rows = [
        {
            "symbol": info.symbol,
            "base_asset": info.base_asset,
            "quote_asset": info.quote_asset,
            "contract_type": info.contract_type,
            "status": info.status,
            "price_precision": info.price_precision,
            "quantity_precision": info.quantity_precision,
            "min_notional": info.min_notional,
            "tick_size": info.tick_size,
            "step_size": info.step_size,
            "updated_at_ms": fetched_at_ms,
        }
        for info in symbols
    ]
    if rows:
        await session.execute(
            text(
                "INSERT INTO market_symbols (symbol, base_asset, quote_asset, contract_type, status, "
                "price_precision, quantity_precision, min_notional, tick_size, step_size, updated_at_ms) "
                "VALUES (:symbol, :base_asset, :quote_asset, :contract_type, :status, :price_precision, "
                ":quantity_precision, :min_notional, :tick_size, :step_size, :updated_at_ms) "
                "ON CONFLICT (symbol) DO UPDATE SET base_asset = :base_asset, quote_asset = :quote_asset, "
                "contract_type = :contract_type, status = :status, price_precision = :price_precision, "
                "quantity_precision = :quantity_precision, min_notional = :min_notional, "
                "tick_size = :tick_size, step_size = :step_size, updated_at_ms = :updated_at_ms"
            ),
            rows,
        )
    return len(rows)


async def log_fetch(
    session: AsyncSession,
    *,
    endpoint: str,
    ok: bool,
    symbol: str | None = None,
    status: int | None = None,
    weight_used: int | None = None,
    latency_ms: int | None = None,
    detail: str | None = None,
    created_at_ms: int,
) -> None:
    await session.execute(
        text(
            "INSERT INTO market_fetch_log (id, endpoint, symbol, ok, status, weight_used, latency_ms, "
            "detail, created_at_ms) VALUES (:id, :endpoint, :symbol, :ok, :status, :weight_used, "
            ":latency_ms, :detail, :created_at_ms)"
        ),
        {
            "id": uuid.uuid4().hex,
            "endpoint": endpoint,
            "symbol": symbol,
            "ok": ok,
            "status": status,
            "weight_used": weight_used,
            "latency_ms": latency_ms,
            "detail": detail,
            "created_at_ms": created_at_ms,
        },
    )
