"""Deterministic setup evaluation. A signal only turns ACTIVE when every check passes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from chef.analysis import Picture
from chef.derivatives import DerivativesSnapshot
from chef.market.models import Candle

# Costs are subtracted before the risk/reward is judged, so a setup cannot look better than it is.
TAKER_FEE_RATE = 0.0005
SLIPPAGE_RATE = 0.0003
STOP_BUFFER_ATR = 0.15
MAX_ZONE_DISTANCE_ATR = 2.0
NEAR_ENTRY_ATR = 0.5
MIN_NET_RR = 2.0

LONG_ZONES = ("support", "ob-bull", "fvg-bull")
SHORT_ZONES = ("resistance", "ob-bear", "fvg-bear")

WAIT = "WAIT"
ACTIVE = "ACTIVE"
NO_TRADE = "NO TRADE"
INVALIDATED = "INVALIDATED"
EXPIRED = "EXPIRED"


@dataclass(frozen=True, slots=True)
class Candidate:
    direction: str
    entry_low: float
    entry_high: float
    entry_ref: float
    stop_loss: float
    tp1: float
    tp2: float
    gross_rr: float
    net_rr: float
    zone_kind: str
    trigger: str | None
    confirmations: Mapping[str, str]
    blockers: tuple[str, ...]
    invalidation: tuple[str, ...]
    opposing: str
    targets_from_levels: bool = False


@dataclass(frozen=True, slots=True)
class SignalDecision:
    symbol: str
    status: str
    direction: str | None
    candidate: Candidate | None
    reasons: tuple[str, ...]
    at_ms: int
    risk_pct: float


def evaluate(
    *,
    symbol: str,
    picture: Picture,
    flow: DerivativesSnapshot | None,
    candles_by_interval: Mapping[str, Sequence[Candle]],
    price: float,
    at_ms: int,
    risk_pct: float = 0.5,
    min_net_rr: float = MIN_NET_RR,
    fee_rate: float = TAKER_FEE_RATE,
    slippage_rate: float = SLIPPAGE_RATE,
) -> SignalDecision:
    atr = _atr(picture)
    if atr is None or atr <= 0:
        return SignalDecision(symbol, NO_TRADE, None, None, ("ATR در دسترس نیست؛ حد ضرر تعریف‌شدنی نیست",), at_ms, risk_pct)
    if picture.bias not in {"up", "down"}:
        return SignalDecision(
            symbol,
            NO_TRADE,
            None,
            None,
            ("جهت تایم‌فریم بالاتر رنج یا نامشخص است",),
            at_ms,
            risk_pct,
        )

    direction = "long" if picture.bias == "up" else "short"
    zone_kinds = LONG_ZONES if direction == "long" else SHORT_ZONES
    zones = [zone for zone in picture.zones if zone.kind in zone_kinds]
    # A cluster level has no width, so it cannot hold an entry; a real zone must.
    usable = [zone for zone in zones if float(zone.high) - float(zone.low) >= atr * 0.05]
    if not usable:
        reason = (
            "ناحیه معاملاتی با پهنا (Order Block یا FVG) وجود ندارد"
            if zones
            else "ناحیه معاملاتی هم‌جهت وجود ندارد"
        )
        return SignalDecision(symbol, NO_TRADE, direction, None, (reason,), at_ms, risk_pct)

    # A short sells into supply overhead; a long buys demand underneath. A zone the
    # price has already left behind is not a fresh entry.
    behind = [
        zone
        for zone in usable
        if (float(zone.high) >= price if direction == "short" else float(zone.low) <= price)
    ]
    if not behind:
        return SignalDecision(
            symbol,
            NO_TRADE,
            direction,
            None,
            ("ناحیه معاملاتی در سمت درست قیمت نیست و از آن عبور شده",),
            at_ms,
            risk_pct,
        )

    zone = min(behind, key=lambda item: abs(price - _proximal(item, direction)))
    distance = abs(price - _proximal(zone, direction))
    if distance > atr * MAX_ZONE_DISTANCE_ATR:
        return SignalDecision(
            symbol,
            WAIT,
            direction,
            None,
            ("قیمت دور از ناحیه معاملاتی است",),
            at_ms,
            risk_pct,
        )

    candidate, blockers = _candidate(
        direction,
        zone,
        picture,
        flow,
        candles_by_interval,
        price,
        atr,
        min_net_rr,
        fee_rate=fee_rate,
        slippage_rate=slippage_rate,
    )
    if candidate is None:
        return SignalDecision(symbol, NO_TRADE, direction, None, tuple(blockers), at_ms, risk_pct)
    if candidate.net_rr < min_net_rr:
        reasons = list(candidate.blockers)
        if candidate.net_rr <= 0:
            reasons.append("پاداش کمتر از کارمزد و اسلیپیج است، پس R:R خالص بی‌معنی است")
        else:
            reasons.append(f"R:R خالص {candidate.net_rr:.2f} کمتر از {min_net_rr:g} است")
        if candidate.gross_rr < min_net_rr:
            reasons.append(f"R:R ناخالص {candidate.gross_rr:.2f} هم کمتر از {min_net_rr:g} است")
        return SignalDecision(symbol, NO_TRADE, direction, candidate, tuple(reasons), at_ms, risk_pct)
    if candidate.blockers:
        return SignalDecision(symbol, WAIT, direction, candidate, candidate.blockers, at_ms, risk_pct)
    return SignalDecision(symbol, ACTIVE, direction, candidate, (), at_ms, risk_pct)


def _atr(picture: Picture) -> float | None:
    for interval in ("1h", "15m", "4h"):
        view = picture.views.get(interval)
        if view is not None and view.atr is not None:
            return view.atr
    return None


def _proximal(zone: object, direction: str) -> float:
    low = float(getattr(zone, "low"))
    high = float(getattr(zone, "high"))
    return high if direction == "long" else low


def _candidate(
    direction: str,
    zone: object,
    picture: Picture,
    flow: DerivativesSnapshot | None,
    candles_by_interval: Mapping[str, Sequence[Candle]],
    price: float,
    atr: float,
    min_net_rr: float,
    *,
    fee_rate: float = TAKER_FEE_RATE,
    slippage_rate: float = SLIPPAGE_RATE,
) -> tuple[Candidate | None, list[str]]:
    entry_low = float(getattr(zone, "low"))
    entry_high = float(getattr(zone, "high"))
    if entry_high - entry_low < atr * 0.05:
        return None, ["ناحیه معاملاتی یک سطح تکی است و پهنای ورود ندارد"]
    entry_ref = entry_high if direction == "long" else entry_low
    if direction == "long":
        stop_loss = entry_low - atr * STOP_BUFFER_ATR
        risk = entry_ref - stop_loss
    else:
        stop_loss = entry_high + atr * STOP_BUFFER_ATR
        risk = stop_loss - entry_ref
    if risk <= 0:
        return None, ["حد ضرر منطقی تعریف نشد"]

    tp1, tp2, from_levels = _targets(direction, picture, entry_ref, risk)
    reward = abs(tp1 - entry_ref)
    costs = entry_ref * (fee_rate * 2 + slippage_rate)
    gross_rr = reward / risk
    net_rr = (reward - costs) / (risk + costs)

    confirmations = _confirmations(direction, picture, flow)
    trigger = _trigger(direction, candles_by_interval)
    blockers: list[str] = []
    if "ساختار" not in confirmations:
        blockers.append("تأیید ساختار ۱ ساعت هم‌جهت نیست")
    if len(confirmations) < 2:
        blockers.append("کمتر از دو خانواده تأیید مستقل وجود دارد")
    if "مشتقات" not in confirmations:
        blockers.append("تأیید مشتقات هم‌جهت نیست")
    if trigger is None:
        blockers.append("تأیید ورود روی ۵ دقیقه شکل نگرفته")
    if abs(price - entry_ref) > atr * NEAR_ENTRY_ATR:
        blockers.append("قیمت داخل ناحیه ورود نیست")

    candidate = Candidate(
        direction=direction,
        entry_low=entry_low,
        entry_high=entry_high,
        entry_ref=entry_ref,
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        gross_rr=gross_rr,
        net_rr=net_rr,
        zone_kind=str(getattr(zone, "kind")),
        trigger=trigger,
        confirmations=confirmations,
        blockers=tuple(blockers),
        invalidation=picture.invalidation,
        opposing=picture.opposing,
        targets_from_levels=from_levels,
    )
    return candidate, blockers


def _targets(
    direction: str, picture: Picture, entry_ref: float, risk: float
) -> tuple[float, float, bool]:
    """Targets from the opposite zones when they exist, otherwise plain R multiples."""
    opposite = SHORT_ZONES if direction == "long" else LONG_ZONES
    levels: list[float] = []
    for zone in picture.zones:
        if zone.kind not in opposite:
            continue
        level = float(zone.low) if direction == "long" else float(zone.high)
        if direction == "long" and level > entry_ref + risk * 0.25:
            levels.append(level)
        if direction == "short" and level < entry_ref - risk * 0.25:
            levels.append(level)
    levels.sort(reverse=direction == "short")
    if levels:
        tp1 = levels[0]
        tp2 = levels[1] if len(levels) > 1 else (
            tp1 + risk if direction == "long" else tp1 - risk
        )
        if direction == "long":
            return tp1, max(tp1, tp2), True
        return tp1, min(tp1, tp2), True
    if direction == "long":
        return entry_ref + 2 * risk, entry_ref + 3 * risk, False
    return entry_ref - 2 * risk, entry_ref - 3 * risk, False


def _confirmations(
    direction: str, picture: Picture, flow: DerivativesSnapshot | None
) -> dict[str, str]:
    found: dict[str, str] = {}
    if picture.bias != ("up" if direction == "long" else "down"):
        return found
    for family in ("ساختار", "مومنتوم", "حجم و VWAP"):
        evidence = picture.confirmations.get(family)
        if evidence:
            found[family] = evidence
    if flow is not None and flow.taker_buy_sell_ratio is not None:
        ratio = flow.taker_buy_sell_ratio
        agrees = ratio > 1.0 if direction == "long" else ratio < 1.0
        if agrees:
            found["مشتقات"] = f"Taker Buy/Sell {ratio:.3f}"
    return found


def _trigger(direction: str, candles_by_interval: Mapping[str, Sequence[Candle]]) -> str | None:
    """Entry confirmation on 5m: two closed candles in the trade direction."""
    five = list(candles_by_interval.get("5m") or [])
    if len(five) < 3:
        return None
    last, previous = five[-1], five[-2]
    if direction == "long" and last.close > previous.close and last.close > last.open:
        return "دو کندل بسته ۵ دقیقه در جهت"
    if direction == "short" and last.close < previous.close and last.close < last.open:
        return "دو کندل بسته ۵ دقیقه در جهت"
    return None



class SignalEngine:
    """Keeps the last evaluation, so /status reports this engine only while it really runs."""

    def __init__(self) -> None:
        self._last_at_ms: int | None = None
        self._last_error: str | None = None

    def evaluate(
        self,
        *,
        symbol: str,
        picture: Picture,
        flow: DerivativesSnapshot | None,
        candles_by_interval: Mapping[str, Sequence[Candle]],
        price: float,
        at_ms: int,
        risk_pct: float = 0.5,
        min_net_rr: float = MIN_NET_RR,
        fee_rate: float = TAKER_FEE_RATE,
        slippage_rate: float = SLIPPAGE_RATE,
    ) -> SignalDecision:
        try:
            decision = evaluate(
                symbol=symbol,
                picture=picture,
                flow=flow,
                candles_by_interval=candles_by_interval,
                price=price,
                at_ms=at_ms,
                risk_pct=risk_pct,
                min_net_rr=min_net_rr,
                fee_rate=fee_rate,
                slippage_rate=slippage_rate,
            )
        except Exception as exc:
            self._last_error = f"{type(exc).__name__}: {exc}"
            raise
        self._last_at_ms = at_ms
        self._last_error = None
        return decision

    def status(self) -> dict[str, object]:
        return {
            "ok": self._last_error is None and self._last_at_ms is not None,
            "last_at_ms": self._last_at_ms,
            "last_error": self._last_error,
        }



def apply_news(decision: SignalDecision, reasons: Sequence[str]) -> SignalDecision:
    """A fresh high-impact event stops a setup from being called active."""
    if not reasons or decision.status != ACTIVE:
        return decision
    return replace(
        decision,
        status=WAIT,
        reasons=decision.reasons + tuple(reasons),
    )
