"""Risk engine: size a position and refuse it when a limit is already used."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chef.config import Settings
from chef.risk import store
from chef.risk.models import REJECTED, PositionPlan, plan_position, symbol_group

logger = logging.getLogger(__name__)

DAY_MS = 24 * 60 * 60 * 1000


def day_start_ms(now_ms: int) -> int:
    moment = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc)
    start = datetime(moment.year, moment.month, moment.day, tzinfo=timezone.utc)
    return int(start.timestamp() * 1000)


class RiskEngine:
    """Keeps the last plan, so /status reports the engine only while it really runs."""

    def __init__(self, *, session_factory: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._last_at_ms: int | None = None
        self._last_error: str | None = None

    async def plan(
        self,
        *,
        telegram_id: int,
        symbol: str,
        direction: str,
        entry: float,
        stop: float,
        balance: float | None,
        risk_pct: float,
        leverage: int,
        signal_id: str | None = None,
        tp1: float | None = None,
        net_rr: float | None = None,
        min_notional: float | None = None,
        step_size: float | None = None,
        now_ms: int,
    ) -> PositionPlan:
        plan = plan_position(
            symbol=symbol,
            direction=direction,
            balance=balance,
            risk_pct=risk_pct,
            entry=entry,
            stop=stop,
            leverage=leverage,
            net_rr=net_rr,
            min_notional=min_notional,
            step_size=step_size,
            fee_pct=self._settings.risk_fee_pct,
            slippage_pct=self._settings.risk_slippage_pct,
            max_risk_pct=self._settings.max_risk_per_trade,
            max_leverage=self._settings.default_max_leverage,
        )
        plan = replace(plan, tp1=tp1)

        limits = await self._limits(
            telegram_id=telegram_id, symbol=symbol, balance=balance, now_ms=now_ms
        )
        if limits:
            plan = replace(plan, status=REJECTED, reasons=plan.reasons + tuple(limits))

        if plan.status != REJECTED:
            try:
                async with self._session_factory() as session:
                    await store.insert_position(
                        session,
                        telegram_id,
                        plan,
                        signal_id=signal_id,
                        group=symbol_group(symbol),
                        opened_at_ms=now_ms,
                    )
                    await session.commit()
            except Exception as exc:
                logger.exception("could not store the position")
                self._last_error = f"{type(exc).__name__}: {exc}"
                plan = replace(plan, status=REJECTED, reasons=plan.reasons + ("ثبت پوزیشن ناموفق بود",))

        self._last_at_ms = now_ms
        if plan.status != REJECTED:
            self._last_error = None
        return plan

    async def limits(
        self, *, telegram_id: int, symbol: str, balance: float | None, now_ms: int
    ) -> list[str]:
        return await self._limits(
            telegram_id=telegram_id, symbol=symbol, balance=balance, now_ms=now_ms
        )

    def status(self) -> dict[str, Any]:
        return {
            "ok": self._last_error is None and self._last_at_ms is not None,
            "last_at_ms": self._last_at_ms,
            "last_error": self._last_error,
        }

    async def _limits(
        self, *, telegram_id: int, symbol: str, balance: float | None, now_ms: int
    ) -> list[str]:
        settings = self._settings
        reasons: list[str] = []
        async with self._session_factory() as session:
            open_now = await store.open_count(session, telegram_id)
            if open_now >= settings.max_open_positions:
                reasons.append(
                    f"حداکثر معامله هم‌زمان ({settings.max_open_positions}) پر است"
                )
            if await store.symbol_open_count(session, telegram_id, symbol) > 0:
                reasons.append(
                    "روی این ارز پوزیشن باز است؛ افزایش حجم (مارتینگل یا میانگین‌گیری) ممنوع"
                )
            group = symbol_group(symbol)
            if await store.group_open_count(session, telegram_id, group) > 0:
                reasons.append(f"در گروه همبسته {group} پوزیشن باز است")
            if balance is not None and balance > 0:
                loss = await store.daily_loss_usd(session, telegram_id, since_ms=day_start_ms(now_ms))
                allowed = balance * settings.daily_loss_limit_pct / 100
                if loss >= allowed:
                    reasons.append(
                        f"حد ضرر روزانه پر شده است ({loss:,.2f} از {allowed:,.2f} USDT)"
                    )
            last = await store.last_closed(session, telegram_id)
        if last is not None and last["pnl_usd"] is not None and last["closed_at_ms"] is not None:
            if float(last["pnl_usd"]) < 0:
                cooling = settings.risk_cooldown_minutes * 60_000
                if now_ms - int(last["closed_at_ms"]) < cooling:
                    reasons.append(
                        f"بعد از ضرر اخیر، {settings.risk_cooldown_minutes} دقیقه خنک‌شدن تمام نشده"
                    )
        return reasons
