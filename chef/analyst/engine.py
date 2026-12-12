"""CHEF AI analyst: answers built from the engines' data, never from imagination.

There is no language model in this build. Every number in an answer comes from a
tool call, a missing datum is named, and a question the engines cannot answer is
answered with what is missing rather than with a guess.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chef.analyst import intents, memory
from chef.analyst.tools import AnalystTools
from chef.config import Settings
from chef.scanner import ScanSummary
from chef.signal_engine import ACTIVE, Evaluation

logger = logging.getLogger(__name__)

WINDOWS_MS: dict[str, int] = {"daily": 86_400_000, "weekly": 7 * 86_400_000}
WINDOW_LABELS: dict[str, str] = {"daily": "روزانه", "weekly": "هفتگی"}


@dataclass(frozen=True, slots=True)
class AnalystAnswer:
    intent: str
    at_ms: int
    symbol: str | None = None
    tools_used: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    note: str | None = None
    evaluation: Evaluation | None = None
    contradictions: tuple[str, ...] = ()
    opposing: str | None = None
    scan: ScanSummary | None = None
    overview: tuple[Any, ...] = ()
    news: tuple[Any, ...] = ()
    news_gate: tuple[str, ...] = ()
    stats: Mapping[str, Any] | None = None
    plan: Any | None = None
    limit_reasons: tuple[str, ...] = ()
    report: Mapping[str, Any] | None = None
    watchlist: tuple[str, ...] = ()


def missing_data(spec: Evaluation) -> tuple[str, ...]:
    """What the answer is standing on that the exchange did not provide."""
    items: list[str] = []
    if spec.flow is None:
        items.append(
            "داده مشتقات در دسترس نیست" + (f": {spec.flow_error}" if spec.flow_error else "")
        )
    items.extend(f"یادداشت داده: {note}" for note in spec.picture.notes)
    if not spec.picture.views:
        items.append("هیچ تایم‌فریمی کندل بسته کافی نداشت")
    if not spec.picture.zones:
        items.append("هیچ ناحیه‌ای (Order Block یا FVG) شناسایی نشد")
    return tuple(items)


def contradictions(spec: Evaluation, gate: tuple[str, ...]) -> tuple[str, ...]:
    """Two pieces of real data that disagree are named, not averaged away."""
    items: list[str] = list(spec.picture.conflicts)
    flow = spec.flow
    candidate = spec.decision.candidate
    if flow is not None and flow.taker_buy_sell_ratio is not None and candidate is not None:
        ratio = flow.taker_buy_sell_ratio
        if candidate.direction == "long" and ratio < 1.0:
            items.append(f"Taker Buy/Sell {ratio:.3f} با سناریوی LONG هم‌جهت نیست")
        elif candidate.direction == "short" and ratio > 1.0:
            items.append(f"Taker Buy/Sell {ratio:.3f} با سناریوی SHORT هم‌جهت نیست")
    if flow is not None and flow.thin_book:
        items.append("دفتر سفارش نازک است؛ اسپرد می‌تواند ورود و خروج را تغییر دهد")
    if spec.picture.bias not in {"up", "down"}:
        items.append("جهت تایم‌فریم بالاتر مشخص نیست؛ نه LONG و نه SHORT تأیید نشده‌اند")
    items.extend(f"رویداد تازه: {reason}" for reason in gate)
    return tuple(items)


def verdict(answer: AnalystAnswer) -> str:
    """The short line kept in memory, so the next question keeps its subject."""
    if answer.scan is not None:
        return f"scan: {len(answer.scan.opportunities)} فرصت"
    if answer.evaluation is not None:
        return f"{answer.evaluation.symbol} {answer.evaluation.decision.status}"
    if answer.intent == intents.REPORT:
        return "گزارش"
    return "بدون داده"


class Analyst:
    """Keeps the last answer, so /status reports this engine only while it runs."""

    def __init__(
        self,
        *,
        tools: AnalystTools,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._tools = tools
        self._session_factory = session_factory
        self._settings = settings
        self._last_at_ms: int | None = None
        self._last_error: str | None = None

    async def answer(
        self,
        question: str,
        *,
        telegram_id: int,
        user_id: str,
        now_ms: int | None = None,
    ) -> AnalystAnswer:
        now = int(time.time() * 1000) if now_ms is None else now_ms
        asked = intents.parse(question)
        async with self._session_factory() as session:
            remembered = await memory.last_symbol(session, telegram_id)

        symbol = asked.symbol or remembered
        note = None
        if (
            asked.symbol is None
            and symbol is not None
            and asked.name in {intents.SYMBOL, intents.RISK}
        ):
            note = f"ارز از پیام قبلی همین گفت‌وگو خوانده شد: {symbol}"

        try:
            answer = await self._dispatch(
                asked,
                symbol=symbol,
                telegram_id=telegram_id,
                user_id=user_id,
                now=now,
                note=note,
            )
        except Exception as exc:
            logger.exception("analyst failed")
            self._last_error = f"{type(exc).__name__}: {exc}"
            answer = AnalystAnswer(
                intent=intents.UNKNOWN,
                at_ms=now,
                symbol=symbol,
                missing=(f"خطای داخلی: {type(exc).__name__}",),
            )

        self._last_at_ms = answer.at_ms
        if not answer.missing or answer.evaluation is not None or answer.scan is not None:
            self._last_error = None
        await self._remember(telegram_id, question, answer, now)
        return answer

    async def report(
        self,
        window: str,
        *,
        telegram_id: int,
        now_ms: int | None = None,
    ) -> AnalystAnswer:
        now = int(time.time() * 1000) if now_ms is None else now_ms
        chosen = window if window in WINDOWS_MS else "daily"
        since = now - WINDOWS_MS[chosen]

        result = await self._tools.report(since_ms=since)
        report: dict[str, Any] = {
            "window": chosen,
            "label": WINDOW_LABELS[chosen],
            "since_ms": since,
            "at_ms": now,
        }
        missing: tuple[str, ...] = ()
        if result.ok:
            report.update(result.data)
        else:
            missing = (f"آمار ثبت‌شده در دسترس نیست: {result.error}",)

        stats_result = await self._tools.performance(telegram_id)
        answer = AnalystAnswer(
            intent=intents.REPORT,
            at_ms=now,
            tools_used=("report", "performance") if stats_result.ok else ("report",),
            missing=missing,
            report=report,
            stats=stats_result.data.get("stats") if stats_result.ok else None,
        )
        self._last_at_ms = now
        self._last_error = None if result.ok else missing[0]
        await self._remember(telegram_id, f"گزارش {WINDOW_LABELS[chosen]}", answer, now)
        return answer

    def status(self) -> dict[str, Any]:
        return {
            "ok": self._last_error is None and self._last_at_ms is not None,
            "last_at_ms": self._last_at_ms,
            "last_error": self._last_error,
        }

    async def _dispatch(
        self,
        asked: intents.Intent,
        *,
        symbol: str | None,
        telegram_id: int,
        user_id: str,
        now: int,
        note: str | None,
    ) -> AnalystAnswer:
        if asked.name == intents.HELP:
            return AnalystAnswer(intent=intents.HELP, at_ms=now)
        if asked.name == intents.SCAN:
            return await self._scan(now)
        if asked.name == intents.REPORT:
            return await self.report(
                asked.window or "daily", telegram_id=telegram_id, now_ms=now
            )
        if asked.name == intents.NEWS:
            return await self._news(symbol, now)
        if asked.name == intents.PERFORMANCE:
            return await self._performance(telegram_id, now)
        if asked.name == intents.MARKET:
            return await self._market_view(now)
        if asked.name == intents.WATCHLIST:
            return await self._watchlist(telegram_id, now)
        if symbol is None:
            # «الان سیگنال داریم؟» is a question about the whole market: scan it.
            return await self._scan(now)
        return await self._symbol(
            symbol,
            now,
            telegram_id=telegram_id,
            user_id=user_id,
            note=note,
            sizing=asked.name == intents.RISK,
        )

    async def _symbol(
        self,
        symbol: str,
        now: int,
        *,
        telegram_id: int,
        user_id: str,
        note: str | None,
        sizing: bool,
    ) -> AnalystAnswer:
        result = await self._tools.evaluate(symbol)
        if not result.ok:
            return AnalystAnswer(
                intent=intents.SYMBOL,
                at_ms=now,
                symbol=symbol,
                tools_used=("evaluate",),
                missing=(f"داده بازار در دسترس نیست: {result.error}",),
                note=note,
            )

        spec: Evaluation = result.data["evaluation"]
        used = ["evaluate"]
        gate: tuple[str, ...] = ()
        news = await self._tools.news(spec.symbol, now_ms=now)
        if news.ok:
            used.append("news")
            gate = tuple(news.data.get("gate") or ())

        plan = None
        limit_reasons: tuple[str, ...] = ()
        if sizing:
            if spec.decision.status != ACTIVE:
                limit_reasons = (
                    "ستاپ ACTIVE نیست، پس حجم معنا ندارد",
                    *spec.decision.reasons,
                )
            else:
                sized = await self._tools.plan(
                    telegram_id=telegram_id, user_id=user_id, spec=spec
                )
                used.append("plan")
                if sized.ok:
                    plan = sized.data.get("plan")
                    limit_reasons = tuple(sized.data.get("limits") or ())
                else:
                    limit_reasons = (f"محاسبه حجم ممکن نشد: {sized.error}",)

        return AnalystAnswer(
            intent=intents.RISK if sizing else intents.SYMBOL,
            at_ms=spec.at_ms,
            symbol=spec.symbol,
            tools_used=tuple(used),
            missing=missing_data(spec),
            note=note,
            evaluation=spec,
            contradictions=contradictions(spec, gate),
            opposing=spec.picture.opposing,
            news_gate=gate,
            plan=plan,
            limit_reasons=limit_reasons,
        )

    async def _scan(self, now: int) -> AnalystAnswer:
        result = await self._tools.scan()
        if not result.ok:
            return AnalystAnswer(
                intent=intents.SCAN,
                at_ms=now,
                tools_used=("scan",),
                missing=(f"اسکن ممکن نشد: {result.error}",),
            )
        summary: ScanSummary = result.data["summary"]
        return AnalystAnswer(
            intent=intents.SCAN,
            at_ms=summary.finished_at_ms,
            tools_used=("scan",),
            scan=summary,
        )

    async def _news(self, symbol: str | None, now: int) -> AnalystAnswer:
        result = await self._tools.news(symbol, now_ms=now)
        if not result.ok:
            return AnalystAnswer(
                intent=intents.NEWS,
                at_ms=now,
                symbol=symbol,
                tools_used=("news",),
                missing=(f"منابع خبری در دسترس نیستند: {result.error}",),
            )
        return AnalystAnswer(
            intent=intents.NEWS,
            at_ms=now,
            symbol=symbol,
            tools_used=("news",),
            news=tuple(result.data.get("items") or ()),
            news_gate=tuple(result.data.get("gate") or ()),
        )

    async def _performance(self, telegram_id: int, now: int) -> AnalystAnswer:
        result = await self._tools.performance(telegram_id)
        if not result.ok:
            return AnalystAnswer(
                intent=intents.PERFORMANCE,
                at_ms=now,
                tools_used=("performance",),
                missing=(f"عملکرد در دسترس نیست: {result.error}",),
            )
        return AnalystAnswer(
            intent=intents.PERFORMANCE,
            at_ms=now,
            tools_used=("performance",),
            stats=result.data.get("stats"),
        )

    async def _market_view(self, now: int) -> AnalystAnswer:
        rows = await self._tools.overview()
        last = await self._tools.last_scan()
        used = ["overview"]
        scan = None
        if last.ok:
            used.append("last_scan")
            scan = last.data.get("summary")
        missing: tuple[str, ...] = ()
        if not rows.ok:
            missing = (f"داده بازار در دسترس نیست: {rows.error}",)
        return AnalystAnswer(
            intent=intents.MARKET,
            at_ms=now,
            tools_used=tuple(used),
            missing=missing,
            overview=tuple(rows.data.get("rows") or ()),
            scan=scan,
        )

    async def _watchlist(self, telegram_id: int, now: int) -> AnalystAnswer:
        result = await self._tools.watchlist(telegram_id)
        return AnalystAnswer(
            intent=intents.WATCHLIST,
            at_ms=now,
            tools_used=("watchlist",),
            watchlist=tuple(result.data.get("symbols") or ()),
            missing=() if result.ok else (f"واچ‌لیست در دسترس نیست: {result.error}",),
        )

    async def _remember(
        self, telegram_id: int, question: str, answer: AnalystAnswer, now: int
    ) -> None:
        try:
            async with self._session_factory() as session:
                await memory.remember(
                    session,
                    telegram_id,
                    role="user",
                    text=question,
                    at_ms=now,
                    intent=answer.intent,
                    symbol=answer.symbol,
                )
                await memory.remember(
                    session,
                    telegram_id,
                    role="chef",
                    text=verdict(answer),
                    at_ms=now + 1,
                    intent=answer.intent,
                    symbol=answer.symbol,
                )
                await memory.trim(
                    session, telegram_id, keep=self._settings.analyst_memory_turns * 2
                )
                await session.commit()
        except Exception:
            logger.exception("could not store the conversation")
