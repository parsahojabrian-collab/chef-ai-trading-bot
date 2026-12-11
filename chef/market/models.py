"""Typed market records, built only from an exchange payload."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _integer(value: Any) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


@dataclass(frozen=True, slots=True)
class Candle:
    symbol: str
    interval: str
    open_time_ms: int
    close_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float | None
    trades: int | None
    closed: bool
    fetched_at_ms: int

    @classmethod
    def from_kline(
        cls, symbol: str, interval: str, raw: list[Any], *, fetched_at_ms: int, now_ms: int
    ) -> "Candle | None":
        """Build from one /fapi/v1/klines row, or None when the row is malformed."""
        if not isinstance(raw, list) or len(raw) < 7:
            return None
        open_time = _integer(raw[0])
        close_time = _integer(raw[6])
        open_price = _number(raw[1])
        high = _number(raw[2])
        low = _number(raw[3])
        close = _number(raw[4])
        volume = _number(raw[5])
        if None in (open_time, close_time, open_price, high, low, close, volume):
            return None
        if high < low or volume < 0:  # a broken row is dropped, not "fixed"
            return None
        return cls(
            symbol=symbol.upper(),
            interval=interval,
            open_time_ms=open_time,
            close_time_ms=close_time,
            open=open_price,
            high=high,
            low=low,
            close=close,
            volume=volume,
            quote_volume=_number(raw[7]) if len(raw) > 7 else None,
            trades=_integer(raw[8]) if len(raw) > 8 else None,
            closed=close_time <= now_ms,
            fetched_at_ms=fetched_at_ms,
        )


@dataclass(frozen=True, slots=True)
class SymbolInfo:
    symbol: str
    base_asset: str
    quote_asset: str
    contract_type: str
    status: str
    price_precision: int
    quantity_precision: int
    min_notional: float | None
    tick_size: float | None
    step_size: float | None

    @classmethod
    def from_exchange_info(cls, entry: dict[str, Any]) -> "SymbolInfo":
        filters = {item.get("filterType"): item for item in entry.get("filters", [])}
        price_filter = filters.get("PRICE_FILTER", {})
        lot_filter = filters.get("LOT_SIZE", {})
        notional_filter = filters.get("MIN_NOTIONAL", {})
        return cls(
            symbol=str(entry.get("symbol", "")).upper(),
            base_asset=str(entry.get("baseAsset", "")),
            quote_asset=str(entry.get("quoteAsset", "")),
            contract_type=str(entry.get("contractType", "")),
            status=str(entry.get("status", "")),
            price_precision=int(entry.get("pricePrecision") or 0),
            quantity_precision=int(entry.get("quantityPrecision") or 0),
            min_notional=_number(notional_filter.get("notional")),
            tick_size=_number(price_filter.get("tickSize")),
            step_size=_number(lot_filter.get("stepSize")),
        )


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    symbol: str
    mark_price: float
    fetched_at_ms: int
    index_price: float | None = None
    last_price: float | None = None
    price_change_pct_24h: float | None = None
    quote_volume_24h: float | None = None
    funding_rate: float | None = None
    next_funding_time_ms: int | None = None
    open_interest: float | None = None
    bid: float | None = None
    ask: float | None = None
    spread_pct: float | None = None


def snapshot_from_payloads(
    symbol: str,
    *,
    premium: dict[str, Any],
    ticker: dict[str, Any] | None,
    open_interest: dict[str, Any] | None,
    book: dict[str, Any] | None,
    fetched_at_ms: int,
) -> MarketSnapshot | None:
    """Combine the exchange responses of one symbol; None when the mark price is missing."""
    mark_price = _number(premium.get("markPrice"))
    if mark_price is None:
        return None
    ticker = ticker or {}
    bid = _number((book or {}).get("bidPrice"))
    ask = _number((book or {}).get("askPrice"))
    spread = None
    if bid and ask and bid > 0:
        spread = (ask - bid) / bid * 100
    return MarketSnapshot(
        symbol=symbol.upper(),
        mark_price=mark_price,
        fetched_at_ms=fetched_at_ms,
        index_price=_number(premium.get("indexPrice")),
        last_price=_number(ticker.get("lastPrice")),
        price_change_pct_24h=_number(ticker.get("priceChangePercent")),
        quote_volume_24h=_number(ticker.get("quoteVolume")),
        funding_rate=_number(premium.get("lastFundingRate")),
        next_funding_time_ms=_integer(premium.get("nextFundingTime")),
        open_interest=_number((open_interest or {}).get("openInterest")),
        bid=bid,
        ask=ask,
        spread_pct=spread,
    )
