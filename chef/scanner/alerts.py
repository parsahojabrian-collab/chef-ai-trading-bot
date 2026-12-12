"""Alerts derived from a scan and from tracked signals. Pure, so they can be tested.

An alert is sent once per recipient and per event; the store keeps that promise
with a unique row, so a repeated scan never repeats the message.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from chef.scanner.models import (
    CONFIRMED,
    EXPIRED,
    NEAR_ENTRY,
    STOP_HIT,
    TP1_HIT,
    Alert,
    Opportunity,
    ScanSummary,
)
from chef.signal_engine import ACTIVE, WAIT

CHANGE_KINDS: dict[str, str] = {
    "INVALIDATED": STOP_HIT,
    "TP1": TP1_HIT,
    "EXPIRED": EXPIRED,
}


def detail(item: Opportunity) -> str:
    parts = [str(item.direction or "—").upper(), f"وضعیت {item.status}"]
    if item.net_rr is not None:
        parts.append(f"R:R خالص {item.net_rr:.2f}")
    if item.distance_atr is not None:
        parts.append(f"فاصله {item.distance_atr:.2f}×ATR")
    if item.reason:
        parts.append(item.reason)
    return " | ".join(parts)


def from_scan(
    summary: ScanSummary,
    watchers: Mapping[str, Sequence[int]],
    *,
    near_entry_atr: float,
) -> list[Alert]:
    """ACTIVE is a confirmation; WAIT close enough to its entry is a near-entry warning."""
    alerts: list[Alert] = []
    for item in summary.opportunities:
        recipients = watchers.get(item.symbol) or ()
        if not recipients:
            continue
        kind: str | None = None
        if item.status == ACTIVE:
            kind = CONFIRMED
        elif (
            item.status == WAIT
            and item.distance_atr is not None
            and item.distance_atr <= near_entry_atr
        ):
            kind = NEAR_ENTRY
        if kind is None:
            continue
        alert = Alert(symbol=item.symbol, kind=kind, detail=detail(item), signal_id=item.signal_id)
        alerts.extend(replace(alert, telegram_id=recipient) for recipient in recipients)
    return alerts


def from_changes(
    changes: Iterable[Mapping[str, object]],
    symbols_by_signal: Mapping[str, str],
    *,
    watchers: Mapping[str, Sequence[int]],
) -> list[Alert]:
    """A tracked status change becomes an alert for the watchers of that symbol."""
    alerts: list[Alert] = []
    for change in changes:
        kind = CHANGE_KINDS.get(str(change.get("status")))
        signal_id = str(change.get("id"))
        symbol = symbols_by_signal.get(signal_id)
        if kind is None or symbol is None:
            continue
        recipients = watchers.get(symbol) or ()
        alert = Alert(symbol=symbol, kind=kind, signal_id=signal_id, detail="تغییر وضعیت پیگیری‌شده")
        alerts.extend(replace(alert, telegram_id=recipient) for recipient in recipients)
    return alerts
