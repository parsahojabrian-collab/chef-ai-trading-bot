"""Multi-timeframe technical picture.

The output is analysis: direction, structure, zones and invalidation. A trade decision
belongs to the signal engine (phase 5), so nothing here says «بخر» or «بفروش».
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from chef.analysis import indicators, structure
from chef.market.models import Candle

# What each timeframe is allowed to decide. 1m can only refine an entry later.
ROLES: dict[str, str] = {
    "1d": "bias",
    "4h": "bias",
    "1h": "structure and entry",
    "15m": "context",
    "5m": "confirm",
}

# With fewer closed candles an indicator is not computed, and the view says so.
MIN_CANDLES = 30


@dataclass(frozen=True, slots=True)
class TimeframeView:
    interval: str
    role: str
    direction: str
    structure: str
    last_event: str | None
    rsi: float | None
    macd: float | None
    atr: float | None
    vwap: float | None
    fisher: float | None
    trigger: float | None
    candles: int


@dataclass(frozen=True, slots=True)
class Picture:
    symbol: str
    bias: str
    bias_sources: tuple[str, ...]
    views: Mapping[str, TimeframeView]
    zones: tuple[structure.Zone, ...]
    confirmations: Mapping[str, str]
    conflicts: tuple[str, ...]
    invalidation: tuple[str, ...]
    opposing: str
    notes: tuple[str, ...]
    at_ms: int
    # 15m zones are context: their width is smaller than a round-trip cost, so an
    # entry and a stop inside them could never pay for the fees of phase 5.
    intraday_zones: tuple[structure.Zone, ...] = ()


def _last(values: Sequence[float | None]) -> float | None:
    return next((value for value in reversed(values) if value is not None), None)


def view(interval: str, candles: Sequence[Candle], *, strength: int = 2) -> TimeframeView:
    closes = [candle.close for candle in candles]
    points = structure.swings(candles, strength)
    breaks = structure.events(candles, points)
    last_break = breaks[-1] if breaks else None
    direction, _ = _direction(closes, structure.structure_state(points), _last(indicators.vwap(candles)))
    line, _, _ = indicators.macd(closes)
    fisher_values, triggers = indicators.fisher(closes)
    return TimeframeView(
        interval=interval,
        role=ROLES.get(interval, "context"),
        direction=direction,
        structure=structure.structure_state(points),
        last_event=None if last_break is None else f"{last_break.kind} {last_break.direction}",
        rsi=_last(indicators.rsi(closes)),
        macd=_last(line),
        atr=_last(indicators.atr(candles)),
        vwap=_last(indicators.vwap(candles)),
        fisher=_last(fisher_values),
        trigger=_last(triggers),
        candles=len(candles),
    )


def _direction(closes: Sequence[float], state: str, vwap_value: float | None) -> tuple[str, list[str]]:
    votes: list[str] = []
    fast = _last(indicators.ema(closes, 20))
    slow = _last(indicators.ema(closes, 50))
    if fast is not None and slow is not None:
        votes.append("up" if fast > slow else "down")
    if state in {"up", "down"}:
        votes.append(state)
    if vwap_value is not None and closes:
        votes.append("up" if closes[-1] > vwap_value else "down")
    ups, downs = votes.count("up"), votes.count("down")
    if ups >= 2 and downs == 0:
        return "up", votes
    if downs >= 2 and ups == 0:
        return "down", votes
    return "range", votes


def build_picture(
    symbol: str,
    candles_by_interval: Mapping[str, Sequence[Candle]],
    *,
    at_ms: int,
    strength: int = 2,
    price: float | None = None,
) -> Picture:
    notes: list[str] = []
    views: dict[str, TimeframeView] = {}
    for interval in ROLES:
        candles = list(candles_by_interval.get(interval, []))
        if len(candles) < MIN_CANDLES:
            notes.append(f"{interval}: کندل بسته کافی نیست ({len(candles)})")
            continue
        views[interval] = view(interval, candles, strength=strength)

    bias, sources = _bias(views, notes)
    # The mark price the user sees decides which side a level sits on.
    reference = price if price is not None else _reference_price(candles_by_interval)
    if reference is not None:
        zones, intraday_zones = _zones(candles_by_interval, reference, strength)
    else:
        zones, intraday_zones = (), ()
    confirmations, conflicts = _confirmations(views, bias)
    invalidation, opposing = _levels(candles_by_interval, bias, strength)
    return Picture(
        symbol=symbol.upper(),
        bias=bias,
        bias_sources=sources,
        views=views,
        zones=zones,
        confirmations=confirmations,
        conflicts=tuple(conflicts),
        invalidation=invalidation,
        opposing=opposing,
        notes=tuple(notes),
        at_ms=at_ms,
        intraday_zones=intraday_zones,
    )


def _bias(views: Mapping[str, TimeframeView], notes: list[str]) -> tuple[str, tuple[str, ...]]:
    directions = {interval: views[interval].direction for interval in ("1d", "4h") if interval in views}
    if not directions:
        return "unknown", ()
    if all(direction == "up" for direction in directions.values()):
        return "up", tuple(directions)
    if all(direction == "down" for direction in directions.values()):
        return "down", tuple(directions)
    if len(directions) == 1:
        only = next(iter(directions.values()))
        if only in {"up", "down"}:
            notes.append("تنها یک تایم‌فریم بالاتر داده داشت")
            return only, tuple(directions)
    notes.append("تایم‌فریم‌های بالاتر هم‌جهت نیستند")
    return "range", tuple(directions)


def _side(level: float, price: float) -> str:
    """A level below the current price is support; at or above it, resistance."""
    return "support" if level < price else "resistance"


def _reference_price(candles_by_interval: Mapping[str, Sequence[Candle]]) -> float | None:
    for interval in ("1h", "4h", "15m"):
        candles = candles_by_interval.get(interval) or []
        if candles:
            return candles[-1].close
    return None


def _zones(
    candles_by_interval: Mapping[str, Sequence[Candle]], price: float, strength: int
) -> tuple[tuple[structure.Zone, ...], tuple[structure.Zone, ...]]:
    """Zones the 1h structure can hold a trade on, and 15m zones kept as context.

    Zones are placed against the current price: a level above it is resistance, below
    it support. The 1h zones hold the entry, the stop and the target of phase 5; the
    15m zones are shown for reading the intraday market, never as an entry.
    """
    kept: dict[str, list[structure.Zone]] = {"1h": [], "15m": []}
    for interval in kept:
        candles = list(candles_by_interval.get(interval, []))
        if len(candles) < MIN_CANDLES:
            continue
        points = structure.swings(candles, strength)
        collected: list[structure.Zone] = []
        collected.extend(structure.imbalances(candles))
        collected.extend(structure.order_blocks(candles, structure.events(candles, points)))
        tolerance = _tolerance(candles)
        for cluster in structure.level_clusters(points, tolerance):
            level = float(cluster["level"])
            collected.append(
                structure.Zone(
                    _side(level, price),
                    level,
                    level,
                    len(candles) - 1,
                    candles[-1].close_time_ms,
                )
            )

        collected.sort(key=lambda zone: zone.index, reverse=True)
        for zone in _order_zones(collected, price):
            middle = (zone.low + zone.high) / 2
            too_close = any(
                other.kind == zone.kind and abs((other.low + other.high) / 2 - middle) <= price * 0.0015
                for other in kept[interval]
            )
            if not too_close:
                kept[interval].append(zone)
    return tuple(kept["1h"][:10]), tuple(kept["15m"][:10])


def _order_zones(zones: Sequence[structure.Zone], price: float) -> list[structure.Zone]:
    """Zones with a width first, because a cluster level cannot hold an entry."""
    return sorted(
        zones,
        key=lambda zone: (
            float(zone.high) - float(zone.low) <= 0,
            abs((zone.low + zone.high) / 2 - price),
        ),
    )


def _tolerance(candles: Sequence[Candle]) -> float:
    price = candles[-1].close if candles else 0.0
    return max(price * 0.0015, 1e-8)


def _confirmations(
    views: Mapping[str, TimeframeView], bias: str
) -> tuple[dict[str, str], list[str]]:
    """At most one evidence per independent family; RSI, MACD and Fisher are one family."""
    confirmations: dict[str, str] = {}
    conflicts: list[str] = []
    if bias not in {"up", "down"}:
        return confirmations, conflicts

    for interval in ("1h", "15m"):
        found = views.get(interval)
        if found is None:
            continue
        if found.structure == bias:
            confirmations.setdefault("ساختار", f"{interval}: {found.structure}")
        elif found.structure in {"up", "down"}:
            conflicts.append(f"ساختار {interval} مخالف جهت کلان است ({found.structure})")

        momentum_ok = (
            found.rsi is not None
            and ((bias == "up" and found.rsi > 50) or (bias == "down" and found.rsi < 50))
            and found.macd is not None
            and ((bias == "up" and found.macd > 0) or (bias == "down" and found.macd < 0))
        )
        if momentum_ok:
            confirmations.setdefault("مومنتوم", f"{interval}: RSI {found.rsi:.1f}, MACD {found.macd:+.4f}")

        if found.vwap is not None:
            above = found.vwap
            if (bias == "up" and found.direction == "up") or (bias == "down" and found.direction == "down"):
                confirmations.setdefault("حجم و VWAP", f"{interval}: VWAP {above:g}")

    return confirmations, conflicts


def _levels(
    candles_by_interval: Mapping[str, Sequence[Candle]], bias: str, strength: int
) -> tuple[tuple[str, ...], str]:
    highs: list[float] = []
    lows: list[float] = []
    for interval in ("1h", "15m"):
        candles = list(candles_by_interval.get(interval, []))
        if len(candles) < MIN_CANDLES:
            continue
        for point in structure.swings(candles, strength)[-4:]:
            if point.kind == "high":
                highs.append(point.price)
            else:
                lows.append(point.price)

    if bias == "up":
        level = min(lows) if lows else None
        lines = () if level is None else (f"بسته شدن زیر {level:g} ساختار صعودی را باطل می‌کند",)
        opposing = (
            "سناریوی مخالف: شکست همان سطح ابطال و بسته شدن زیر آن، جهت را نزولی می‌کند."
            if level is not None
            else "سناریوی مخالف بدون سوئینگ مشخص قابل تعریف نیست."
        )
        return lines, opposing
    if bias == "down":
        level = max(highs) if highs else None
        lines = () if level is None else (f"بسته شدن بالای {level:g} ساختار نزولی را باطل می‌کند",)
        opposing = (
            "سناریوی مخالف: شکست همان سطح ابطال و بسته شدن بالای آن، جهت را صعودی می‌کند."
            if level is not None
            else "سناریوی مخالف بدون سوئینگ مشخص قابل تعریف نیست."
        )
        return lines, opposing
    if highs and lows:
        return (
            (f"خروج از بازه {min(lows):g} تا {max(highs):g} جهت را مشخص می‌کند",),
            "سناریوی مخالف: ماندن داخل بازه یعنی رنج و نبود ستاپ جهت‌دار.",
        )
    return (), "برای جهت‌گیری، داده کافی وجود ندارد."



class TechnicalEngine:
    """Keeps the last run, so /status reports this engine only while it really works."""

    def __init__(self) -> None:
        self._last_at_ms: int | None = None
        self._last_error: str | None = None

    def build(
        self,
        symbol: str,
        candles_by_interval: Mapping[str, Sequence[Candle]],
        *,
        at_ms: int,
        strength: int = 2,
        price: float | None = None,
    ) -> Picture:
        try:
            picture = build_picture(
                symbol,
                candles_by_interval,
                at_ms=at_ms,
                strength=strength,
                price=price,
            )
        except Exception as exc:
            self._last_error = f"{type(exc).__name__}: {exc}"
            raise
        if not picture.views:
            self._last_error = "no timeframe had enough closed candles"
            return picture
        self._last_at_ms = at_ms
        self._last_error = None
        return picture

    def status(self) -> dict[str, object]:
        return {
            "ok": self._last_error is None and self._last_at_ms is not None,
            "last_at_ms": self._last_at_ms,
            "last_error": self._last_error,
        }
