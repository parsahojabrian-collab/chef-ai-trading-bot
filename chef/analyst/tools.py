"""Real tools for the analyst: each one calls an engine and reports what it got.

There is no value in here that did not come from an exchange answer or a recorded
row. A tool that fails comes back with ``ok=False`` and its reason, so the answer
can name what is missing instead of filling the gap.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chef.analyst.store import alert_counts, position_counts, signal_counts
from chef.analysis import TechnicalEngine
from chef.backtest import paper
from chef.config import Settings
from chef.db import repo
from chef.derivatives import DerivativesService
from chef.market import MarketDataService, MarketError
from chef.news import NewsService
from chef.risk import RiskEngine
from chef.risk.models import plan_position
from chef.scanner import ScanBusy, ScannerService
from chef.signal_engine import Evaluation, SignalEngine, evaluate_symbol

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ToolResult:
    name: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    at_ms: int | None = None


class AnalystTools:
    def __init__(
        self,
        *,
        market: MarketDataService,
        analysis: TechnicalEngine,
        derivatives: DerivativesService,
        signals: SignalEngine,
        news: NewsService,
        risk: RiskEngine,
        scanner: ScannerService,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._market = market
        self._analysis = analysis
        self._derivatives = derivatives
        self._signals = signals
        self._news = news
        self._risk = risk
        self._scanner = scanner
        self._session_factory = session_factory
        self._settings = settings

    async def evaluate(self, symbol: str) -> ToolResult:
        """Snapshot, candles, structure, derivatives and the decision for one symbol."""
        try:
            spec = await evaluate_symbol(
                market=self._market,
                analysis=self._analysis,
                derivatives=self._derivatives,
                signals=self._signals,
                symbol=symbol,
                risk_pct=self._settings.risk_per_trade_default,
                min_net_rr=self._settings.signal_min_net_rr,
                fee_rate=self._settings.risk_fee_pct / 100,
                slippage_rate=self._settings.risk_slippage_pct / 100,
                tolerate_flow_error=True,
            )
        except MarketError as exc:
            return ToolResult("evaluate", False, error=str(exc))
        return ToolResult("evaluate", True, {"evaluation": spec}, at_ms=spec.at_ms)

    async def news(self, symbol: str | None, *, now_ms: int) -> ToolResult:
        if self._news.status().get("last_at_ms") is None:
            try:
                await self._news.refresh(now_ms=now_ms)
            except Exception as exc:
                return ToolResult("news", False, error=f"{type(exc).__name__}: {exc}")
        try:
            items = await self._news.latest(now_ms=now_ms, symbol=symbol, limit=5)
            gate = await self._news.gate(now_ms=now_ms)
        except Exception as exc:
            return ToolResult("news", False, error=f"{type(exc).__name__}: {exc}")
        return ToolResult("news", True, {"items": items, "gate": gate}, at_ms=now_ms)

    async def scan(self) -> ToolResult:
        """A fresh scan; if one is already running, the last stored one is used."""
        try:
            summary = await self._scanner.scan()
        except ScanBusy:
            summary = await self._scanner.latest()
            if summary is None:
                return ToolResult("scan", False, error="اسکن در حال اجراست و نتیجه قبلی هم نیست")
            return ToolResult("scan", True, {"summary": summary}, at_ms=summary.finished_at_ms)
        except MarketError as exc:
            return ToolResult("scan", False, error=str(exc))
        return ToolResult("scan", True, {"summary": summary}, at_ms=summary.finished_at_ms)

    async def overview(self) -> ToolResult:
        try:
            rows = await self._market.overview(limit=self._settings.market_top_symbols)
        except MarketError as exc:
            return ToolResult("overview", False, error=str(exc))
        return ToolResult("overview", True, {"rows": rows}, at_ms=rows[0].fetched_at_ms if rows else None)

    async def performance(self, telegram_id: int) -> ToolResult:
        async with self._session_factory() as session:
            stats = await paper.performance(session, telegram_id)
        return ToolResult("performance", True, {"stats": stats})

    async def plan(self, *, telegram_id: int, user_id: str, spec: Evaluation) -> ToolResult:
        """A sizing preview for an ACTIVE setup. Nothing is stored by this tool."""
        candidate = spec.decision.candidate
        if candidate is None:
            return ToolResult("plan", False, error="ستاپی برای محاسبه حجم وجود ندارد")
        async with self._session_factory() as session:
            values = await repo.get_settings(session, user_id)
        balance = values.get("account_balance")
        amount = float(balance) if isinstance(balance, (int, float)) else None
        risk_pct = float(values.get("risk_per_trade_pct") or self._settings.risk_per_trade_default)
        leverage = int(values.get("max_leverage") or self._settings.default_max_leverage)
        try:
            info = await self._market.symbol_info(spec.symbol)
        except MarketError as exc:
            return ToolResult("plan", False, error=str(exc))

        limits = await self._risk.limits(
            telegram_id=telegram_id, symbol=spec.symbol, balance=amount, now_ms=spec.at_ms
        )
        plan = plan_position(
            symbol=spec.symbol,
            direction=candidate.direction,
            balance=amount,
            risk_pct=risk_pct,
            entry=candidate.entry_ref,
            stop=candidate.stop_loss,
            leverage=leverage,
            net_rr=candidate.net_rr,
            min_notional=info.min_notional,
            step_size=info.step_size,
            fee_pct=self._settings.risk_fee_pct,
            slippage_pct=self._settings.risk_slippage_pct,
            max_risk_pct=self._settings.max_risk_per_trade,
            max_leverage=self._settings.default_max_leverage,
        )
        return ToolResult(
            "plan",
            True,
            {"plan": replace(plan, tp1=candidate.tp1), "limits": tuple(limits)},
            at_ms=spec.at_ms,
        )

    async def report(self, *, since_ms: int) -> ToolResult:
        async with self._session_factory() as session:
            signals = await signal_counts(session, since_ms=since_ms)
            positions = await position_counts(session, since_ms=since_ms)
            alerts = await alert_counts(session, since_ms=since_ms)
        return ToolResult(
            "report",
            True,
            {"signals": signals, "positions": positions, "alerts": alerts},
        )

    async def last_scan(self) -> ToolResult:
        summary = await self._scanner.latest()
        if summary is None:
            return ToolResult("last_scan", False, error="هنوز اسکنی ثبت نشده است")
        return ToolResult("last_scan", True, {"summary": summary}, at_ms=summary.finished_at_ms)

    async def watchlist(self, telegram_id: int) -> ToolResult:
        symbols = await self._scanner.watchlist(telegram_id)
        return ToolResult("watchlist", True, {"symbols": tuple(symbols)})
