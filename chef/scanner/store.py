"""Scan history, the watchlist and one row per alert, so nothing is sent twice."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from chef.scanner.models import Opportunity


async def insert_run(
    session: AsyncSession,
    *,
    started_at_ms: int,
    finished_at_ms: int,
    scanned: int,
    active: int,
    waiting: int,
    rejected: int,
    note: str,
) -> str:
    run_id = uuid.uuid4().hex
    await session.execute(
        text(
            "INSERT INTO scan_runs (id, started_at_ms, finished_at_ms, scanned, active, waiting, "
            "rejected, note) VALUES (:id, :started, :finished, :scanned, :active, :waiting, "
            ":rejected, :note)"
        ),
        {
            "id": run_id,
            "started": started_at_ms,
            "finished": finished_at_ms,
            "scanned": scanned,
            "active": active,
            "waiting": waiting,
            "rejected": rejected,
            "note": note or None,
        },
    )
    return run_id


async def insert_opportunities(
    session: AsyncSession,
    run_id: str,
    opportunities: Iterable[Opportunity],
    *,
    created_at_ms: int,
) -> int:
    rows = [
        {
            "id": uuid.uuid4().hex,
            "run_id": run_id,
            "symbol": item.symbol,
            "direction": item.direction,
            "status": item.status,
            "net_rr": item.net_rr,
            "distance_atr": item.distance_atr,
            "confirmations": item.confirmations,
            "score": item.score,
            "reason": item.reason,
            "created_at_ms": created_at_ms,
        }
        for item in opportunities
    ]
    if rows:
        await session.execute(
            text(
                "INSERT INTO scan_opportunities (id, run_id, symbol, direction, status, net_rr, "
                "distance_atr, confirmations, score, reason, created_at_ms) VALUES (:id, :run_id, "
                ":symbol, :direction, :status, :net_rr, :distance_atr, :confirmations, :score, "
                ":reason, :created_at_ms)"
            ),
            rows,
        )
    return len(rows)


async def latest_run(session: AsyncSession) -> dict[str, Any] | None:
    row = (
        await session.execute(
            text(
                "SELECT id, started_at_ms, finished_at_ms, scanned, active, waiting, rejected, note "
                "FROM scan_runs ORDER BY finished_at_ms DESC LIMIT 1"
            )
        )
    ).mappings().first()
    if row is None:
        return None
    run = dict(row)
    rows = (
        await session.execute(
            text(
                "SELECT symbol, direction, status, net_rr, distance_atr, confirmations, score, "
                "reason FROM scan_opportunities WHERE run_id = :run ORDER BY score DESC LIMIT 20"
            ),
            {"run": run["id"]},
        )
    ).mappings().all()
    run["opportunities"] = [dict(item) for item in rows]
    return run


async def watch(session: AsyncSession, telegram_id: int, symbol: str, *, at_ms: int) -> None:
    await session.execute(
        text(
            "INSERT INTO watchlist (telegram_id, symbol, created_at_ms) VALUES (:id, :symbol, :at) "
            "ON CONFLICT (telegram_id, symbol) DO NOTHING"
        ),
        {"id": telegram_id, "symbol": symbol.upper(), "at": at_ms},
    )


async def unwatch(session: AsyncSession, telegram_id: int, symbol: str) -> None:
    await session.execute(
        text("DELETE FROM watchlist WHERE telegram_id = :id AND symbol = :symbol"),
        {"id": telegram_id, "symbol": symbol.upper()},
    )


async def watchlist(session: AsyncSession, telegram_id: int) -> list[str]:
    rows = (
        await session.execute(
            text("SELECT symbol FROM watchlist WHERE telegram_id = :id ORDER BY symbol"),
            {"id": telegram_id},
        )
    ).scalars().all()
    return [str(row) for row in rows]


async def watch_rows(session: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await session.execute(text("SELECT telegram_id, symbol FROM watchlist"))
    ).mappings().all()
    return [dict(row) for row in rows]


async def alert_exists(
    session: AsyncSession,
    *,
    telegram_id: int,
    symbol: str,
    kind: str,
    signal_id: str | None,
) -> bool:
    """A repeated scan must not send the same event twice."""
    row = (
        await session.execute(
            text(
                "SELECT 1 FROM scanner_alerts WHERE telegram_id = :id AND symbol = :symbol "
                "AND signal_id = :signal AND kind = :kind LIMIT 1"
            ),
            {"id": telegram_id, "symbol": symbol.upper(), "signal": signal_id or "", "kind": kind},
        )
    ).first()
    return row is not None


async def record_alert(
    session: AsyncSession,
    *,
    telegram_id: int,
    symbol: str,
    kind: str,
    signal_id: str | None,
    detail: str,
    at_ms: int,
) -> bool:
    """True only for the first time this event reaches this user."""
    key = signal_id or ""
    if await alert_exists(
        session, telegram_id=telegram_id, symbol=symbol, kind=kind, signal_id=key
    ):
        return False
    await session.execute(
        text(
            "INSERT INTO scanner_alerts (id, telegram_id, symbol, signal_id, kind, detail, "
            "created_at_ms) VALUES (:id, :telegram_id, :symbol, :signal, :kind, :detail, :at)"
        ),
        {
            "id": uuid.uuid4().hex,
            "telegram_id": telegram_id,
            "symbol": symbol.upper(),
            "signal": key,
            "kind": kind,
            "detail": detail or None,
            "at": at_ms,
        },
    )
    await session.commit()
    return True


async def recent_alerts(
    session: AsyncSession, telegram_id: int, *, limit: int = 5
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                "SELECT symbol, kind, detail, created_at_ms FROM scanner_alerts "
                "WHERE telegram_id = :id ORDER BY created_at_ms DESC LIMIT :limit"
            ),
            {"id": telegram_id, "limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


def summary_from_run(run: dict[str, Any]) -> Sequence[Opportunity]:
    """Rows read back from the table become the same shape a fresh scan returns."""
    return [
        Opportunity(
            symbol=str(row["symbol"]),
            status=str(row["status"]),
            direction=row.get("direction"),
            net_rr=None if row.get("net_rr") is None else float(row["net_rr"]),
            distance_atr=None if row.get("distance_atr") is None else float(row["distance_atr"]),
            confirmations=int(row["confirmations"]),
            score=float(row["score"]),
            reason=str(row.get("reason") or ""),
        )
        for row in run.get("opportunities") or ()
    ]
