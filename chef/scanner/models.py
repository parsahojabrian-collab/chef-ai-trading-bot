"""What a scan produced: every opportunity, its evidence score and its alerts."""

from __future__ import annotations

from dataclasses import dataclass

from chef.market.models import MarketSnapshot
from chef.signal_engine import ACTIVE, WAIT, Evaluation, SignalDecision

SCAN_REJECTED = "REJECTED"

NEAR_ENTRY = "NEAR_ENTRY"
CONFIRMED = "CONFIRMED"
STOP_HIT = "STOP_HIT"
TP1_HIT = "TP1_HIT"
EXPIRED = "EXPIRED"
# The record that a new ACTIVE setup was already sent to the operator.
SIGNAL_SENT = "SIGNAL_SENT"

ALERT_LABELS: dict[str, str] = {
    NEAR_ENTRY: "نزدیک شدن به ناحیه ورود",
    CONFIRMED: "تأیید ورود",
    STOP_HIT: "رسیدن به حد ضرر",
    TP1_HIT: "رسیدن به تارگت اول",
    EXPIRED: "خروج از اعتبار زمانی",
    SIGNAL_SENT: "سیگنال جدید",
}


@dataclass(frozen=True, slots=True)
class Opportunity:
    """One scanned symbol. ``score`` orders evidence, it is never a probability."""

    symbol: str
    status: str
    direction: str | None
    net_rr: float | None
    distance_atr: float | None
    confirmations: int
    score: float
    reason: str
    signal_id: str | None = None
    spec: Evaluation | None = None

    @property
    def decision(self) -> SignalDecision | None:
        return None if self.spec is None else self.spec.decision

    @property
    def tradable(self) -> bool:
        return self.status in {WAIT, ACTIVE}


@dataclass(frozen=True, slots=True)
class ScanSummary:
    started_at_ms: int
    finished_at_ms: int
    scanned: int
    opportunities: tuple[Opportunity, ...] = ()
    rejected: tuple[Opportunity, ...] = ()
    notes: tuple[str, ...] = ()
    run_id: str | None = None

    @property
    def active(self) -> tuple[Opportunity, ...]:
        return tuple(item for item in self.opportunities if item.status == ACTIVE)

    @property
    def waiting(self) -> tuple[Opportunity, ...]:
        return tuple(item for item in self.opportunities if item.status == WAIT)


@dataclass(frozen=True, slots=True)
class SignalNotice:
    """One ACTIVE setup after the news gate, with what could not be checked."""

    symbol: str
    decision: SignalDecision
    snapshot: MarketSnapshot
    note: str | None = None


@dataclass(frozen=True, slots=True)
class Alert:
    symbol: str
    kind: str
    detail: str = ""
    signal_id: str | None = None
    telegram_id: int | None = None

    @property
    def label(self) -> str:
        return ALERT_LABELS.get(self.kind, self.kind)
