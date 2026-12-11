"""Market structure: swings, HH/HL, BOS, CHoCH, zones, sweeps and imbalances.

Every rule works on closed candles and is deterministic, so a test can pin it down.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from chef.market.models import Candle


@dataclass(frozen=True, slots=True)
class Swing:
    index: int
    price: float
    kind: str  # "high" or "low"
    time_ms: int


@dataclass(frozen=True, slots=True)
class Event:
    kind: str  # "BOS" or "CHoCH"
    direction: str  # "up" or "down"
    index: int
    price: float
    time_ms: int


@dataclass(frozen=True, slots=True)
class Zone:
    kind: str
    low: float
    high: float
    index: int
    time_ms: int


def swings(candles: Sequence[Candle], strength: int = 2) -> list[Swing]:
    """A candle is a swing high/low when no neighbour within `strength` bars beats it."""
    found: list[Swing] = []
    if strength < 1:
        raise ValueError("strength must be at least 1")
    for index in range(strength, len(candles) - strength):
        candle = candles[index]
        left = candles[index - strength : index]
        right = candles[index + 1 : index + strength + 1]
        if candle.high > max(item.high for item in left) and candle.high > max(item.high for item in right):
            found.append(Swing(index, candle.high, "high", candle.close_time_ms))
        if candle.low < min(item.low for item in left) and candle.low < min(item.low for item in right):
            found.append(Swing(index, candle.low, "low", candle.close_time_ms))
    return found


def labels(points: Sequence[Swing]) -> list[tuple[Swing, str]]:
    """Name each swing against the previous one of the same kind: HH/LH for highs, HL/LL for lows."""
    result: list[tuple[Swing, str]] = []
    previous_high: Swing | None = None
    previous_low: Swing | None = None
    for point in points:
        if point.kind == "high":
            if previous_high is not None:
                result.append((point, "HH" if point.price > previous_high.price else "LH"))
            previous_high = point
        else:
            if previous_low is not None:
                result.append((point, "HL" if point.price > previous_low.price else "LL"))
            previous_low = point
    return result


def structure_state(points: Sequence[Swing]) -> str:
    """The last two labels decide: HH/HL up, LH/LL down, anything else mixed."""
    recent = labels(points)[-2:]
    names = {label for _, label in recent}
    if len(recent) < 2:
        return "unknown"
    if names <= {"HH", "HL"}:
        return "up"
    if names <= {"LH", "LL"}:
        return "down"
    return "mixed"


def events(candles: Sequence[Candle], points: Sequence[Swing]) -> list[Event]:
    """A close beyond the last swing is a BOS, or a CHoCH when it flips the structure."""
    found: list[Event] = []
    for point in points:
        after = candles[point.index + 1 :]
        if not after:
            continue
        if point.kind == "high":
            breaker = next((candle for candle in after if candle.close > point.price), None)
            if breaker is None:
                continue
            state_before = structure_state([item for item in points if item.index < point.index])
            kind = "CHoCH" if state_before == "down" else "BOS"
            found.append(Event(kind, "up", after.index(breaker) + point.index + 1, point.price, breaker.close_time_ms))
        else:
            breaker = next((candle for candle in after if candle.close < point.price), None)
            if breaker is None:
                continue
            state_before = structure_state([item for item in points if item.index < point.index])
            kind = "CHoCH" if state_before == "up" else "BOS"
            found.append(
                Event(kind, "down", after.index(breaker) + point.index + 1, point.price, breaker.close_time_ms)
            )
    return found


def equal_levels(points: Sequence[Swing], tolerance: float) -> list[tuple[float, float, str]]:
    """Two swing highs (or lows) inside the tolerance form one liquidity pool."""
    pools: list[tuple[float, float, str]] = []
    for kind in ("high", "low"):
        same = [point for point in points if point.kind == kind]
        for previous, current in zip(same, same[1:]):
            if abs(current.price - previous.price) <= tolerance:
                pools.append((min(previous.price, current.price), max(previous.price, current.price), kind))
    return pools


def sweeps(candles: Sequence[Candle], points: Sequence[Swing]) -> list[dict[str, object]]:
    """A wick beyond a swing that closes back inside: liquidity taken, not broken."""
    found: list[dict[str, object]] = []
    for point in points:
        for candle in candles[point.index + 1 :]:
            if point.kind == "high" and candle.high > point.price and candle.close < point.price:
                found.append(
                    {"level": point.price, "direction": "up", "time_ms": candle.close_time_ms,
                     "wick": candle.high}
                )
                break
            if point.kind == "low" and candle.low < point.price and candle.close > point.price:
                found.append(
                    {"level": point.price, "direction": "down", "time_ms": candle.close_time_ms,
                     "wick": candle.low}
                )
                break
    return found


def imbalances(candles: Sequence[Candle]) -> list[Zone]:
    """A three-candle fair value gap, stored as the price range that was skipped."""
    found: list[Zone] = []
    for index in range(2, len(candles)):
        first, _, third = candles[index - 2], candles[index - 1], candles[index]
        if first.high < third.low:
            found.append(Zone("fvg-bull", first.high, third.low, index, third.close_time_ms))
        elif first.low > third.high:
            found.append(Zone("fvg-bear", third.high, first.low, index, third.close_time_ms))
    return found


def order_blocks(candles: Sequence[Candle], breaks: Sequence[Event], lookback: int = 10) -> list[Zone]:
    """The last opposite candle before a BOS/CHoCH supplies the order block of that move."""
    found: list[Zone] = []
    for event in breaks:
        start = max(event.index - lookback, 0)
        window = list(enumerate(candles))[start : event.index]
        if event.direction == "up":
            match = next(
                ((index, item) for index, item in reversed(window) if item.close < item.open), None
            )
        else:
            match = next(
                ((index, item) for index, item in reversed(window) if item.close > item.open), None
            )
        if match is None:
            continue
        index, candle = match
        kind = "ob-bull" if event.direction == "up" else "ob-bear"
        found.append(Zone(kind, candle.low, candle.high, index, candle.close_time_ms))
    return found


def level_clusters(points: Sequence[Swing], tolerance: float) -> list[dict[str, object]]:
    """Swing levels that were touched more than once become support or resistance."""
    clusters: list[dict[str, object]] = []
    used: set[int] = set()
    ordered = sorted(range(len(points)), key=lambda index: points[index].price)
    for position, index in enumerate(ordered):
        if index in used:
            continue
        group = [index]
        for other in ordered[position + 1 :]:
            if other in used:
                continue
            if abs(points[other].price - points[index].price) <= tolerance:
                group.append(other)
                used.add(other)
        if len(group) >= 2:
            prices = [points[item].price for item in group]
            clusters.append(
                {"level": sum(prices) / len(prices), "touches": len(group), "kind": points[index].kind}
            )
        used.add(index)
    return sorted(clusters, key=lambda cluster: int(cluster["touches"]), reverse=True)


def breakouts(candles: Sequence[Candle], points: Sequence[Swing]) -> list[dict[str, object]]:
    """A close beyond a swing is a breakout; a wick beyond with a close back is a fakeout."""
    found: list[dict[str, object]] = []
    for point in points:
        for candle in candles[point.index + 1 :]:
            if point.kind == "high":
                if candle.close > point.price:
                    found.append({"kind": "breakout", "level": point.price, "time_ms": candle.close_time_ms})
                    break
                if candle.high > point.price:
                    found.append({"kind": "fakeout", "level": point.price, "time_ms": candle.close_time_ms})
                    break
            else:
                if candle.close < point.price:
                    found.append({"kind": "breakout", "level": point.price, "time_ms": candle.close_time_ms})
                    break
                if candle.low < point.price:
                    found.append({"kind": "fakeout", "level": point.price, "time_ms": candle.close_time_ms})
                    break
    return found
