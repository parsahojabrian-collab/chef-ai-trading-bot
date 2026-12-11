"""Deterministic indicators over closed candles. No number here comes from a model."""

from __future__ import annotations

import math
from collections.abc import Sequence

from chef.market.models import Candle

Number = float | None


def ema(values: Sequence[float], period: int) -> list[Number]:
    """Exponential moving average; the first value appears at index period - 1."""
    if period <= 0:
        raise ValueError("period must be positive")
    if len(values) < period:
        return [None] * len(values)
    k = 2 / (period + 1)
    current = sum(values[:period]) / period
    result: list[Number] = [None] * (period - 1) + [current]
    for value in values[period:]:
        current += (value - current) * k
        result.append(current)
    return result


def sma(values: Sequence[float], period: int) -> Number:
    if period <= 0 or len(values) < period:
        return None
    return sum(values[-period:]) / period


def rsi(closes: Sequence[float], period: int = 14) -> list[Number]:
    """Wilder's RSI. A pure uptrend gives 100 and a pure downtrend gives 0."""
    result: list[Number] = [None] * len(closes)
    if period <= 0 or len(closes) <= period:
        return result

    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period
    result[period] = _rsi_value(average_gain, average_loss)

    for index in range(period + 1, len(closes)):
        average_gain = (average_gain * (period - 1) + gains[index - 1]) / period
        average_loss = (average_loss * (period - 1) + losses[index - 1]) / period
        result[index] = _rsi_value(average_gain, average_loss)
    return result


def _rsi_value(average_gain: float, average_loss: float) -> float:
    if average_loss == 0:
        return 100.0
    strength = average_gain / average_loss
    return 100 - (100 / (1 + strength))


def macd(
    closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[list[Number], list[Number], list[Number]]:
    """MACD line, signal line and histogram, aligned with the closes."""
    fast_line = ema(closes, fast)
    slow_line = ema(closes, slow)
    line: list[Number] = [
        None if fast_value is None or slow_value is None else fast_value - slow_value
        for fast_value, slow_value in zip(fast_line, slow_line)
    ]
    signal_line = _ema_sparse(line, signal)
    histogram: list[Number] = [
        None if value is None or base is None else value - base
        for value, base in zip(line, signal_line)
    ]
    return line, signal_line, histogram


def _ema_sparse(values: Sequence[Number], period: int) -> list[Number]:
    """EMA that keeps the alignment of a series with leading Nones."""
    start = next((index for index, value in enumerate(values) if value is not None), None)
    if start is None or len(values) - start < period:
        return [None] * len(values)
    dense = [float(value) for value in values[start:]]
    computed = ema(dense, period)
    return [None] * start + computed


def true_ranges(candles: Sequence[Candle]) -> list[float]:
    ranges: list[float] = []
    for index, candle in enumerate(candles):
        if index == 0:
            ranges.append(candle.high - candle.low)
            continue
        previous_close = candles[index - 1].close
        ranges.append(
            max(
                candle.high - candle.low,
                abs(candle.high - previous_close),
                abs(candle.low - previous_close),
            )
        )
    return ranges


def atr(candles: Sequence[Candle], period: int = 14) -> list[Number]:
    """Wilder's average true range."""
    ranges = true_ranges(candles)
    result: list[Number] = [None] * len(candles)
    if period <= 0 or len(ranges) < period:
        return result
    current = sum(ranges[:period]) / period
    result[period - 1] = current
    for index in range(period, len(ranges)):
        current = (current * (period - 1) + ranges[index]) / period
        result[index] = current
    return result


def vwap(candles: Sequence[Candle]) -> list[float]:
    """VWAP over the supplied window, not over an exchange session."""
    result: list[float] = []
    cumulative_value = 0.0
    cumulative_volume = 0.0
    for candle in candles:
        typical = (candle.high + candle.low + candle.close) / 3
        cumulative_value += typical * candle.volume
        cumulative_volume += candle.volume
        result.append(typical if cumulative_volume == 0 else cumulative_value / cumulative_volume)
    return result


def fisher(closes: Sequence[float], period: int = 10) -> tuple[list[Number], list[Number]]:
    """Fisher transform of the median price and its trigger line (the previous value)."""
    values: list[Number] = [None] * len(closes)
    triggers: list[Number] = [None] * len(closes)
    if period <= 0 or len(closes) < period:
        return values, triggers

    previous_value = 0.0
    previous_fisher = 0.0
    for index in range(period - 1, len(closes)):
        window = closes[index - period + 1 : index + 1]
        low, high = min(window), max(window)
        position = 0.0 if high == low else (closes[index] - low) / (high - low) - 0.5
        smoothed = 0.33 * 2 * position + 0.67 * previous_value
        smoothed = max(min(smoothed, 0.999), -0.999)
        current = 0.5 * math.log((1 + smoothed) / (1 - smoothed)) + 0.5 * previous_fisher
        values[index] = current
        triggers[index] = previous_fisher
        previous_value = smoothed
        previous_fisher = current
    return values, triggers
