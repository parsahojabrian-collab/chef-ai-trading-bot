"""Signals and their history: every change of status is appended, never overwritten silently."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from chef.market.models import Candle
from chef.signal_engine.engine import (
    ACTIVE,
    EXPIRED,
    INVALIDATED,
    NO_TRADE,
    WAIT,
    Candidate,
    SignalDecision,
)

OPEN_STATUSES = (WAIT, ACTIVE)


async def insert_signal(
    session: AsyncSession, decision: SignalDecision, *, expires_at_ms: int
) -> str | None:
    candidate = decision.candidate
    if candidate is None:
        return None
    signal_id = uuid.uuid4().hex
    await session.execute(
        text(
            "INSERT INTO signals (id, symbol, direction, status, timeframe, entry_low, entry_high, "
            "entry_ref, stop_loss, tp1, tp2, gross_rr, net_rr, risk_pct, structure_note, "
            "liquidity_note, derivatives_note, opposing_note, invalidation_note, created_at_ms, "
            "updated_at_ms, expires_at_ms) VALUES (:id, :symbol, :direction, :status, :timeframe, "
            ":entry_low, :entry_high, :entry_ref, :stop_loss, :tp1, :tp2, :gross_rr, :net_rr, "
            ":risk_pct, :structure_note, :liquidity_note, :derivatives_note, :opposing_note, "
            ":invalidation_note, :created_at_ms, :updated_at_ms, :expires_at_ms)"
        ),
        {
            "id": signal_id,
            "symbol": decision.symbol,
            "direction": candidate.direction,
            "status": decision.status,
            "timeframe": "15m setup / 5m entry",
            "entry_low": candidate.entry_low,
            "entry_high": candidate.entry_high,
            "entry_ref": candidate.entry_ref,
            "stop_loss": candidate.stop_loss,
            "tp1": candidate.tp1,
            "tp2": candidate.tp2,
            "gross_rr": candidate.gross_rr,
            "net_rr": candidate.net_rr,
            "risk_pct": decision.risk_pct,
            "structure_note": candidate.confirmations.get("ساختار"),
            "liquidity_note": candidate.zone_kind,
            "derivatives_note": candidate.confirmations.get("مشتقات"),
            "opposing_note": candidate.opposing,
            "invalidation_note": " | ".join(candidate.invalidation),
            "created_at_ms": decision.at_ms,
            "updated_at_ms": decision.at_ms,
            "expires_at_ms": expires_at_ms,
        },
    )
    await _insert_update(session, signal_id, decision.status, "صدور سیگنال", None, decision.at_ms)
    return signal_id


async def recent_signals(session: AsyncSession, *, limit: int = 5) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                "SELECT id, symbol, direction, status, entry_ref, stop_loss, tp1, tp2, net_rr, "
                "created_at_ms, updated_at_ms FROM signals ORDER BY created_at_ms DESC LIMIT :limit"
            ),
            {"limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def open_signals(session: AsyncSession, *, symbol: str) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                "SELECT id, symbol, direction, status, stop_loss, tp1, tp2, expires_at_ms, "
                "created_at_ms FROM signals WHERE symbol = :symbol AND status IN ('WAIT', 'ACTIVE') "
                "ORDER BY created_at_ms DESC"
            ),
            {"symbol": symbol.upper()},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def track(
    session: AsyncSession,
    rows: Iterable[Mapping[str, Any]],
    candles: Sequence[Candle],
    *,
    now_ms: int,
) -> list[dict[str, Any]]:
    """Stop, target, invalidation and expiry are read from closed candles after the signal."""
    changes: list[dict[str, Any]] = []
    for row in rows:
        status = str(row["status"])
        if status not in OPEN_STATUSES:
            continue
        if now_ms > int(row["expires_at_ms"]):
            await _change(session, row, EXPIRED, "اعتبار زمانی تمام شد", None, now_ms)
            changes.append({"id": row["id"], "status": EXPIRED})
            continue
        later = [candle for candle in candles if candle.close_time_ms > int(row["created_at_ms"])]
        long = str(row["direction"]) == "long"
        for candle in later:
            stop_hit = candle.low <= float(row["stop_loss"]) if long else candle.high >= float(row["stop_loss"])
            if stop_hit:
                await _change(session, row, INVALIDATED, "حد ضرر لمس شد", candle.close, candle.close_time_ms)
                changes.append({"id": row["id"], "status": INVALIDATED})
                break
            tp1_hit = candle.high >= float(row["tp1"]) if long else candle.low <= float(row["tp1"])
            if tp1_hit:
                await _insert_update(session, str(row["id"]), "TP1", "تارگت اول لمس شد", candle.close, candle.close_time_ms)
                changes.append({"id": row["id"], "status": "TP1"})
    return changes


async def _change(
    session: AsyncSession,
    row: Mapping[str, Any],
    status: str,
    reason: str,
    price: float | None,
    at_ms: int,
) -> None:
    await session.execute(
        text("UPDATE signals SET status = :status, updated_at_ms = :at_ms WHERE id = :id"),
        {"status": status, "at_ms": at_ms, "id": row["id"]},
    )
    await _insert_update(session, str(row["id"]), status, reason, price, at_ms)


async def _insert_update(
    session: AsyncSession,
    signal_id: str,
    status: str,
    reason: str,
    price: float | None,
    at_ms: int,
) -> None:
    await session.execute(
        text(
            "INSERT INTO signal_updates (id, signal_id, status, reason, price, at_ms) "
            "VALUES (:id, :signal_id, :status, :reason, :price, :at_ms)"
        ),
        {
            "id": uuid.uuid4().hex,
            "signal_id": signal_id,
            "status": status,
            "reason": reason,
            "price": price,
            "at_ms": at_ms,
        },
    )


def candidate_summary(candidate: Candidate | None) -> dict[str, Any]:
    if candidate is None:
        return {}
    return {
        "direction": candidate.direction,
        "entry_low": candidate.entry_low,
        "entry_high": candidate.entry_high,
        "stop_loss": candidate.stop_loss,
        "tp1": candidate.tp1,
        "tp2": candidate.tp2,
        "net_rr": candidate.net_rr,
    }



async def latest_signal(session: AsyncSession, *, symbol: str) -> dict[str, Any] | None:
    """The newest evaluation, whatever its status, so /position can explain a rejection."""
    row = (
        await session.execute(
            text(
                "SELECT id, symbol, direction, status, entry_ref, stop_loss, tp1, net_rr, created_at_ms "
                "FROM signals WHERE symbol = :symbol ORDER BY created_at_ms DESC LIMIT 1"
            ),
            {"symbol": symbol.upper()},
        )
    ).mappings().first()
    return dict(row) if row else None
