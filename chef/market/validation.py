"""Data quality rules: what may be used in an analysis and what may not."""

from __future__ import annotations

from collections.abc import Iterable

from chef.market.models import Candle

INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "5m": 5 * 60_000,
    "15m": 15 * 60_000,
    "1h": 60 * 60_000,
    "4h": 4 * 60 * 60_000,
    "1d": 24 * 60 * 60_000,
}


def dedupe(candles: Iterable[Candle]) -> list[Candle]:
    """One candle per open time, newest row wins, oldest first."""
    by_open: dict[int, Candle] = {candle.open_time_ms: candle for candle in candles}
    return [by_open[open_time] for open_time in sorted(by_open)]


def find_gaps(candles: Iterable[Candle], interval_ms: int) -> list[tuple[int, int]]:
    """Missing ranges between consecutive candles, as (after_close_ms, next_open_ms)."""
    ordered = sorted(candles, key=lambda candle: candle.open_time_ms)
    gaps: list[tuple[int, int]] = []
    for previous, current in zip(ordered, ordered[1:]):
        if current.open_time_ms - previous.open_time_ms > interval_ms:
            gaps.append((previous.close_time_ms, current.open_time_ms))
    return gaps


def usable_candles(candles: Iterable[Candle], *, now_ms: int) -> list[Candle]:
    """Closed candles only: a forming candle must never stand in as a finished one."""
    return [candle for candle in candles if candle.closed and candle.close_time_ms <= now_ms]


def is_fresh(fetched_at_ms: int, *, now_ms: int, max_age_ms: int) -> bool:
    age = now_ms - fetched_at_ms
    return 0 <= age <= max_age_ms
