"""Derivatives and liquidity service: fetch, validate, store, report honestly."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chef.derivatives import rules, store
from chef.derivatives.models import (
    DerivativesSnapshot,
    book_stats,
    change_over,
    cvd_from_klines,
    funding_point,
    open_interest_points,
    taker_flow,
)
from chef.market.client import BinanceFuturesClient, MarketError

logger = logging.getLogger(__name__)

OI_PERIOD = "1h"
OI_WINDOWS: dict[str, int] = {
    "1h": 3_600_000,
    "4h": 4 * 3_600_000,
    "24h": 24 * 3_600_000,
}


class DerivativesService:
    """Shares the market client; the market service owns and closes it."""

    def __init__(
        self,
        *,
        client: BinanceFuturesClient,
        session_factory: async_sessionmaker[AsyncSession],
        depth_limit: int = 100,
        thin_book_usdt: float = 250_000,
        band_pct: float = 0.5,
    ) -> None:
        self._client = client
        self._session_factory = session_factory
        self._depth_limit = depth_limit
        self._thin_book_usdt = thin_book_usdt
        self._band_pct = band_pct
        self._last_ok_ms: int | None = None
        self._last_error: str | None = None

    async def snapshot(self, symbol: str) -> DerivativesSnapshot:
        symbol = self._normalise(symbol)
        fetched_at = self._client.now_ms()
        try:
            now_ms = await self._client.server_time_ms()
            open_interest_raw = await self._client.get(
                "/futures/data/openInterestHist",
                {"symbol": symbol, "period": OI_PERIOD, "limit": 30},
            )
            funding_raw = await self._client.get(
                "/fapi/v1/fundingRate", {"symbol": symbol, "limit": 3}
            )
            taker_raw = await self._client.get(
                "/futures/data/takerlongshortRatio",
                {"symbol": symbol, "period": OI_PERIOD, "limit": 2},
            )
            book_raw = await self._client.get(
                "/fapi/v1/depth", {"symbol": symbol, "limit": self._depth_limit}
            )
            klines_raw = await self._client.get(
                "/fapi/v1/klines", {"symbol": symbol, "interval": "15m", "limit": 60}
            )
        except MarketError as exc:
            self._failed(symbol, exc)
            raise

        points = open_interest_points(open_interest_raw)
        funding = funding_point(funding_raw)
        flow = taker_flow(taker_raw)
        cvd, cvd_change, cvd_candles = cvd_from_klines(klines_raw, now_ms=now_ms)
        bid, ask, imbalance, spread, thin = book_stats(
            book_raw, band_pct=self._band_pct, thin_book_usdt=self._thin_book_usdt
        )

        notes: list[str] = []
        if not points:
            notes.append("تاریخچه Open Interest در دسترس نیست")
        if funding is None:
            notes.append("فاندینگ در دسترس نیست")
        if flow is None:
            notes.append("Taker Buy/Sell در دسترس نیست")
        if cvd is None:
            notes.append("کندل بسته کافی برای CVD نبود")
        if bid is None:
            notes.append("دفتر سفارش در دسترس نیست")

        snapshot = DerivativesSnapshot(
            symbol=symbol,
            fetched_at_ms=fetched_at,
            open_interest=points[-1].value if points else None,
            oi_change_pct={label: change_over(points, window) for label, window in OI_WINDOWS.items()},
            funding_rate=None if funding is None else funding[0],
            funding_time_ms=None if funding is None else funding[1],
            taker_buy_sell_ratio=None if flow is None else flow[0],
            taker_buy_volume=None if flow is None else flow[1],
            taker_sell_volume=None if flow is None else flow[2],
            cvd=cvd,
            cvd_change=cvd_change,
            cvd_candles=cvd_candles,
            bid_liquidity=bid,
            ask_liquidity=ask,
            book_imbalance=imbalance,
            spread_pct=spread,
            thin_book=thin,
            notes=tuple(notes),
        )

        await self._persist(points, snapshot)
        self._last_ok_ms = fetched_at
        self._last_error = None
        return snapshot

    def status(self) -> dict[str, Any]:
        return {
            "ok": self._last_error is None and self._last_ok_ms is not None,
            "last_ok_ms": self._last_ok_ms,
            "last_error": self._last_error,
        }

    def liquidation_note(self) -> str:
        return rules.LIQUIDATION_UNAVAILABLE

    def _normalise(self, symbol: str) -> str:
        cleaned = symbol.strip().upper()
        return cleaned if cleaned.endswith("USDT") else f"{cleaned}USDT"

    def _failed(self, symbol: str, error: MarketError) -> None:
        self._last_error = f"{symbol}: {error}"
        logger.warning("derivatives failed: %s", self._last_error)

    async def _persist(self, points: list[Any], snapshot: DerivativesSnapshot) -> None:
        try:
            async with self._session_factory() as session:
                await store.insert_snapshot(session, snapshot)
                await store.upsert_open_interest(
                    session,
                    symbol=snapshot.symbol,
                    period=OI_PERIOD,
                    points=points,
                    fetched_at_ms=snapshot.fetched_at_ms,
                )
                await session.commit()
        except Exception:
            logger.exception("could not store derivatives data")


def oi_reading(price_change_pct: float | None, snapshot: DerivativesSnapshot) -> str:
    return rules.oi_price_reading(price_change_pct, snapshot.oi_change_pct.get("1h"))


def funding_reading(snapshot: DerivativesSnapshot) -> str:
    return rules.funding_reading(snapshot.funding_rate)


def book_reading(snapshot: DerivativesSnapshot) -> str:
    return rules.book_reading(snapshot.book_imbalance, snapshot.spread_pct, snapshot.thin_book)


Persist = Callable[[AsyncSession], Awaitable[None]]
