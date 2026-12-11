"""Parsing of the derivatives endpoints. Nothing here fills a gap with a guess."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field


def _number(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _integer(value: object) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


@dataclass(frozen=True, slots=True)
class OpenInterestPoint:
    time_ms: int
    value: float
    value_usdt: float | None


@dataclass(frozen=True, slots=True)
class DerivativesSnapshot:
    symbol: str
    fetched_at_ms: int
    open_interest: float | None = None
    oi_change_pct: Mapping[str, float | None] = field(default_factory=dict)
    funding_rate: float | None = None
    funding_time_ms: int | None = None
    taker_buy_sell_ratio: float | None = None
    taker_buy_volume: float | None = None
    taker_sell_volume: float | None = None
    cvd: float | None = None
    cvd_change: float | None = None
    cvd_candles: int = 0
    bid_liquidity: float | None = None
    ask_liquidity: float | None = None
    book_imbalance: float | None = None
    spread_pct: float | None = None
    thin_book: bool | None = None
    notes: tuple[str, ...] = ()


def open_interest_points(raw: object) -> list[OpenInterestPoint]:
    """History rows, oldest first, from /futures/data/openInterestHist."""
    if not isinstance(raw, list):
        return []
    points: list[OpenInterestPoint] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        time_ms = _integer(row.get("timestamp"))
        value = _number(row.get("sumOpenInterest"))
        if time_ms is None or value is None:
            continue
        points.append(OpenInterestPoint(time_ms, value, _number(row.get("sumOpenInterestValue"))))
    return sorted(points, key=lambda point: point.time_ms)


def change_over(points: Sequence[OpenInterestPoint], window_ms: int) -> float | None:
    """Percent change of open interest over a window, or None when the window is not covered."""
    if len(points) < 2:
        return None
    latest = points[-1]
    target = latest.time_ms - window_ms
    older = next((point for point in reversed(points) if point.time_ms <= target), None)
    if older is None or older.value == 0:
        return None
    return (latest.value - older.value) / older.value * 100


def funding_point(raw: object) -> tuple[float, int] | None:
    """The newest funding rate and its time, from /fapi/v1/fundingRate."""
    if not isinstance(raw, list) or not raw:
        return None
    for row in reversed(raw):
        if not isinstance(row, dict):
            continue
        rate = _number(row.get("fundingRate"))
        time_ms = _integer(row.get("fundingTime"))
        if rate is not None and time_ms is not None:
            return rate, time_ms
    return None


def taker_flow(raw: object) -> tuple[float, float, float] | None:
    """ratio, buy volume and sell volume of the newest row, from takerlongshortRatio."""
    if not isinstance(raw, list) or not raw:
        return None
    row = raw[-1]
    if not isinstance(row, dict):
        return None
    ratio = _number(row.get("buySellRatio"))
    bought = _number(row.get("buyVol"))
    sold = _number(row.get("sellVol"))
    if ratio is None or bought is None or sold is None:
        return None
    return ratio, bought, sold


def cvd_from_klines(raw: object, *, now_ms: int) -> tuple[float | None, float | None, int]:
    """Cumulative volume delta from taker buys of closed candles, and its last four candles."""
    if not isinstance(raw, list):
        return None, None, 0
    deltas: list[float] = []
    for row in raw:
        if not isinstance(row, list) or len(row) < 10:
            continue
        close_time = _integer(row[6])
        volume = _number(row[5])
        taken = _number(row[9])
        if close_time is None or volume is None or taken is None or close_time > now_ms:
            continue
        deltas.append(2 * taken - volume)
    if not deltas:
        return None, None, 0
    change = sum(deltas[-4:]) if len(deltas) >= 4 else None
    return sum(deltas), change, len(deltas)


def book_stats(
    raw: object, *, band_pct: float = 0.5, thin_book_usdt: float = 250_000
) -> tuple[float | None, float | None, float | None, float | None, bool | None]:
    """Bid and ask depth inside the band, imbalance, spread, and whether the book is thin."""
    if not isinstance(raw, dict):
        return None, None, None, None, None
    bids = raw.get("bids")
    asks = raw.get("asks")
    if not isinstance(bids, list) or not isinstance(asks, list) or not bids or not asks:
        return None, None, None, None, None
    try:
        best_bid = float(bids[0][0])
        best_ask = float(asks[0][0])
    except (IndexError, TypeError, ValueError):
        return None, None, None, None, None
    if best_bid <= 0 or best_ask <= 0:
        return None, None, None, None, None

    middle = (best_bid + best_ask) / 2
    band = middle * band_pct / 100
    bid_depth = _depth(bids, best_bid, best_bid - band)
    ask_depth = _depth(asks, best_ask, best_ask + band)
    imbalance = None
    if bid_depth + ask_depth > 0:
        imbalance = (bid_depth - ask_depth) / (bid_depth + ask_depth)
    spread = (best_ask - best_bid) / best_bid * 100 if best_bid else None
    thin = bid_depth + ask_depth < thin_book_usdt
    return bid_depth, ask_depth, imbalance, spread, thin


def _depth(levels: Sequence[object], start: float, limit: float) -> float:
    total = 0.0
    low, high = min(start, limit), max(start, limit)
    for level in levels:
        try:
            price = float(level[0])  # type: ignore[index]
            quantity = float(level[1])  # type: ignore[index]
        except (IndexError, TypeError, ValueError):
            continue
        if low <= price <= high:
            total += price * quantity
    return total
