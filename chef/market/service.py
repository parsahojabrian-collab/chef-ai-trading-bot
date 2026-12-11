"""Market data service: fetch, validate, store, and report what actually happened."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chef.market.client import BinanceFuturesClient, MarketError, MarketRejected, MarketUnavailable
from chef.market.models import Candle, MarketSnapshot, SymbolInfo, snapshot_from_payloads
from chef.market.validation import INTERVAL_MS, dedupe, find_gaps, is_fresh, usable_candles

logger = logging.getLogger(__name__)


def normalise_symbol(raw: str) -> str:
    symbol = raw.strip().upper()
    if symbol and not symbol.endswith("USDT"):
        symbol = f"{symbol}USDT"
    return symbol


class MarketDataService:
    def __init__(
        self,
        *,
        client: BinanceFuturesClient,
        session_factory: async_sessionmaker[AsyncSession],
        max_age_seconds: int = 60,
    ) -> None:
        self._client = client
        self._session_factory = session_factory
        self._max_age_ms = max_age_seconds * 1000
        self._last_ok_ms: int | None = None
        self._last_error: str | None = None
        self._last_symbol: str | None = None

    async def snapshot(self, symbol: str) -> MarketSnapshot:
        symbol = normalise_symbol(symbol)
        fetched_at = self._client.now_ms()
        try:
            premium = await self._client.get("/fapi/v1/premiumIndex", {"symbol": symbol})
            open_interest = await self._client.get("/fapi/v1/openInterest", {"symbol": symbol})
            book = await self._client.get("/fapi/v1/ticker/bookTicker", {"symbol": symbol})
            ticker = await self._client.get("/fapi/v1/ticker/24hr", {"symbol": symbol})
        except MarketError as exc:
            self._failed(symbol, exc)
            raise

        snapshot = snapshot_from_payloads(
            symbol,
            premium=premium,
            ticker=ticker,
            open_interest=open_interest,
            book=book,
            fetched_at_ms=fetched_at,
        )
        if snapshot is None:
            error = MarketUnavailable(f"{symbol}: the exchange did not send a mark price")
            self._failed(symbol, error)
            raise error

        await self._persist(lambda session: _store_snapshot(session, snapshot))
        self._ok(symbol, fetched_at)
        return snapshot

    async def overview(self, *, limit: int = 8) -> list[MarketSnapshot]:
        fetched_at = self._client.now_ms()
        try:
            premium_list = await self._client.get("/fapi/v1/premiumIndex")
            ticker_list = await self._client.get("/fapi/v1/ticker/24hr")
        except MarketError as exc:
            self._failed("ALL", exc)
            raise

        if not isinstance(premium_list, list) or not isinstance(ticker_list, list):
            error = MarketUnavailable("market overview: the exchange sent an unexpected payload")
            self._failed("ALL", error)
            raise error

        tickers = {item.get("symbol"): item for item in ticker_list if isinstance(item, dict)}
        rows: list[MarketSnapshot] = []
        for entry in premium_list:
            if not isinstance(entry, dict) or not str(entry.get("symbol", "")).endswith("USDT"):
                continue
            snapshot = snapshot_from_payloads(
                str(entry.get("symbol")),
                premium=entry,
                ticker=tickers.get(entry.get("symbol")),
                open_interest=None,
                book=None,
                fetched_at_ms=fetched_at,
            )
            if snapshot is not None and snapshot.quote_volume_24h:
                rows.append(snapshot)

        rows.sort(key=lambda row: row.quote_volume_24h or 0.0, reverse=True)
        selected = rows[: max(limit, 1)]
        await self._persist(lambda session: _store_snapshots(session, selected))
        self._ok("ALL", fetched_at)
        return selected

    async def candles(self, symbol: str, interval: str = "4h", *, limit: int = 50) -> list[Candle]:
        symbol = normalise_symbol(symbol)
        if interval not in INTERVAL_MS:
            raise MarketRejected(f"{interval}: is not one of {', '.join(INTERVAL_MS)}")

        fetched_at = self._client.now_ms()
        try:
            now_ms = await self._client.server_time_ms()
            raw = await self._client.get(
                "/fapi/v1/klines", {"symbol": symbol, "interval": interval, "limit": limit}
            )
        except MarketError as exc:
            self._failed(symbol, exc)
            raise

        if not isinstance(raw, list):
            error = MarketUnavailable(f"{symbol} {interval}: the exchange sent an unexpected payload")
            self._failed(symbol, error)
            raise error

        parsed = [
            candle
            for candle in (
                Candle.from_kline(symbol, interval, row, fetched_at_ms=fetched_at, now_ms=now_ms)
                for row in raw
            )
            if candle is not None
        ]
        ordered = dedupe(parsed)
        gaps = find_gaps(ordered, INTERVAL_MS[interval])
        if gaps:
            logger.warning("%s %s has %s gap(s), newest %s", symbol, interval, len(gaps), gaps[-1])

        await self._persist(lambda session: _store_candles(session, symbol, interval, ordered))
        self._ok(symbol, fetched_at)
        return usable_candles(ordered, now_ms=now_ms)

    async def symbol_info(self, symbol: str) -> SymbolInfo:
        symbol = normalise_symbol(symbol)
        fetched_at = self._client.now_ms()
        try:
            payload = await self._client.get("/fapi/v1/exchangeInfo")
        except MarketError as exc:
            self._failed(symbol, exc)
            raise

        entries = payload.get("symbols", []) if isinstance(payload, dict) else []
        for entry in entries:
            if str(entry.get("symbol", "")).upper() == symbol:
                info = SymbolInfo.from_exchange_info(entry)
                await self._persist(lambda session: _store_symbol(session, info, fetched_at))
                self._ok(symbol, fetched_at)
                return info
        error = MarketRejected(f"{symbol}: not listed on USD-M futures")
        self._failed(symbol, error)
        raise error

    async def fresh(self, snapshot: MarketSnapshot) -> bool:
        now_ms = self._client.now_ms()
        return is_fresh(snapshot.fetched_at_ms, now_ms=now_ms, max_age_ms=self._max_age_ms)

    def status(self) -> dict[str, Any]:
        return {
            "ok": self._last_error is None and self._last_ok_ms is not None,
            "last_ok_ms": self._last_ok_ms,
            "last_symbol": self._last_symbol,
            "last_error": self._last_error,
            "client": self._client.describe(),
        }

    async def close(self) -> None:
        await self._client.close()

    def _ok(self, symbol: str, fetched_at_ms: int) -> None:
        self._last_ok_ms = fetched_at_ms
        self._last_symbol = symbol
        self._last_error = None

    def _failed(self, symbol: str, error: MarketError) -> None:
        self._last_error = f"{symbol}: {error}"
        logger.warning("market data failed: %s", self._last_error)

    async def _persist(self, work: Callable[[AsyncSession], Awaitable[Any]]) -> None:
        """Storage is a convenience, never a reason to lose a fetched answer."""
        try:
            async with self._session_factory() as session:
                await work(session)
                await session.commit()
        except Exception:
            logger.exception("could not store market data")


async def _store_snapshot(session: AsyncSession, snapshot: MarketSnapshot) -> None:
    from chef.market import store

    await store.insert_snapshot(session, snapshot)


async def _store_snapshots(session: AsyncSession, snapshots: list[MarketSnapshot]) -> None:
    from chef.market import store

    for snapshot in snapshots:
        await store.insert_snapshot(session, snapshot)


async def _store_candles(session: AsyncSession, symbol: str, interval: str, candles: list[Candle]) -> None:
    from chef.market import store

    if not candles:
        return
    await store.upsert_candles(session, candles)
    await store.log_fetch(
        session,
        endpoint="klines",
        symbol=symbol,
        ok=True,
        status=200,
        weight_used=None,
        latency_ms=None,
        detail=f"{interval}: {len(candles)} candles",
        created_at_ms=candles[-1].fetched_at_ms,
    )


async def _store_symbol(session: AsyncSession, info: SymbolInfo, fetched_at_ms: int) -> None:
    from chef.market import store

    await store.upsert_symbols(session, [info], fetched_at_ms=fetched_at_ms)
