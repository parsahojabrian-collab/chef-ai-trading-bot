"""Scan service: run the scan, keep its history, and deliver one alert per event."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chef.config import Settings
from chef.constants import FLAG_MAINTENANCE
from chef.db import repo
from chef.market import MarketDataService, MarketError
from chef.scanner import alerts as alert_rules
from chef.scanner import store
from chef.scanner.models import SIGNAL_SENT, Alert, Opportunity, ScanSummary, SignalNotice
from chef.scanner.scanner import MarketScanner
from chef.signal_engine import ACTIVE, CANDLE_LIMIT, apply_news, store as signal_store

logger = logging.getLogger(__name__)

Deliver = Callable[[int, Alert], Awaitable[None]]
DeliverSignal = Callable[[int, SignalNotice], Awaitable[None]]
# How many rejected symbols the scheduled scan writes to the log.
REJECT_LOG_COUNT = 3

# Persian blocker words and the short code written to the log instead, so a log line
# stays ASCII and a phone can copy it without mangling the right-to-left text.
REASON_CODES: tuple[tuple[str, str], ...] = (
    ("ساختار ۱ ساعت هم‌جهت نیست", "structure_1h"),
    ("کمتر از دو خانواده", "families_lt_2"),
    ("مشتقات هم‌جهت نیست", "derivatives"),
    ("تأیید ورود روی ۵ دقیقه", "trigger_5m"),
    ("داخل ناحیه ورود نیست", "not_in_entry_zone"),
    ("دور از ناحیه معاملاتی", "far_from_zone"),
    ("R:R خالص", "net_rr"),
    ("R:R ناخالص", "gross_rr"),
    ("کارمزد", "costs"),
    ("جهت تایم‌فریم بالاتر", "bias_range"),
    ("ناحیه معاملاتی", "zone"),
    ("حد ضرر", "stop"),
    ("ATR", "atr"),
)


def reason_codes(reason: str) -> str:
    """The short codes of a blocker; `other` when no known phrase is in it."""
    codes = [code for fragment, code in REASON_CODES if fragment in reason]
    return ",".join(codes) if codes else "other"


class ScanBusy(Exception):
    """A scan is already running; a second one would double the exchange load."""


class ScanTooSoon(Exception):
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        super().__init__(f"next scan in {seconds:g}s")


class ScannerService:
    """Keeps the last scan, so /status reports this engine only while it runs."""

    def __init__(
        self,
        *,
        scanner: MarketScanner,
        market: MarketDataService,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        deliver: Deliver | None = None,
        deliver_signal: DeliverSignal | None = None,
        news: Any = None,
    ) -> None:
        self._scanner = scanner
        self._market = market
        self._session_factory = session_factory
        self._settings = settings
        self._deliver_alert = deliver
        self._deliver_signal = deliver_signal
        self._news = news
        self._lock = asyncio.Lock()
        self._last_started_ms: int | None = None
        self._last_finished_ms: int | None = None
        self._last_scanned = 0
        self._last_error: str | None = None

    async def scan(
        self, *, limit: int | None = None, force: bool = False, deliver: bool = True
    ) -> ScanSummary:
        if self._lock.locked():
            raise ScanBusy("اسکن قبلی هنوز تمام نشده است")
        async with self._lock:
            now_ms = int(time.time() * 1000)
            gap_ms = self._settings.scan_min_seconds_between * 1000
            if not force and self._last_started_ms and now_ms - self._last_started_ms < gap_ms:
                raise ScanTooSoon((gap_ms - (now_ms - self._last_started_ms)) / 1000)
            self._last_started_ms = now_ms

            try:
                summary = await self._scanner.scan(
                    limit=limit or self._settings.scan_max_symbols, now_ms=now_ms
                )
            except MarketError as exc:
                self._last_error = str(exc)
                logger.warning("scan failed: %s", exc)
                raise
            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("scan failed")
                raise

            stored = await self._store(summary)
            if deliver:
                await self._deliver_signals(stored, now_ms=stored.finished_at_ms)
                await self._deliver(stored, now_ms=stored.finished_at_ms)
            self._last_finished_ms = stored.finished_at_ms
            self._last_scanned = stored.scanned
            self._last_error = None
            return stored

    async def latest(self) -> ScanSummary | None:
        """The last stored scan, for a caller that must not start another one."""
        async with self._session_factory() as session:
            run = await store.latest_run(session)
        if run is None:
            return None
        return ScanSummary(
            started_at_ms=int(run["started_at_ms"]),
            finished_at_ms=int(run["finished_at_ms"]),
            scanned=int(run["scanned"]),
            opportunities=tuple(store.summary_from_run(run)),
            notes=() if not run.get("note") else (str(run["note"]),),
            run_id=str(run["id"]),
        )

    async def auto_scan(self) -> None:
        """Called by the periodic task: the emergency stop and the gap are respected."""
        async with self._session_factory() as session:
            maintenance = await repo.get_flag(session, FLAG_MAINTENANCE)
        if maintenance:
            logger.info("scan skipped: maintenance mode is on")
            return
        try:
            summary = await self.scan()
        except (ScanBusy, ScanTooSoon):
            logger.info("scan skipped: another one is running or too recent")
        except MarketError as exc:
            logger.warning("scheduled scan failed: %s", exc)
        except Exception:
            logger.exception("scheduled scan failed")
        else:
            # The log is the only place an operator sees a scheduled scan, so the reasons
            # of the waiting and the first rejects ride on the same line as the counts:
            # a short `tail` still shows why nothing became an active signal.
            details = [
                f"waiting {item.symbol} [{reason_codes(item.reason)}]"
                for item in summary.waiting
            ]
            details.extend(
                f"rejected {item.symbol} [{reason_codes(item.reason)}]"
                for item in summary.rejected[:REJECT_LOG_COUNT]
            )
            logger.info(
                "scheduled scan: %d symbols, %d active, %d waiting, %d rejected%s",
                summary.scanned,
                len(summary.active),
                len(summary.waiting),
                len(summary.rejected),
                f" | {' | '.join(details)}" if details else "",
            )

    def status(self) -> dict[str, Any]:
        return {
            "ok": self._last_error is None and self._last_finished_ms is not None,
            "last_at_ms": self._last_finished_ms,
            "last_error": self._last_error,
            "scanned": self._last_scanned,
        }

    async def _store(self, summary: ScanSummary) -> ScanSummary:
        expires_ms = self._settings.signal_validity_hours * 3_600_000
        stored: list[Opportunity] = []
        async with self._session_factory() as session:
            run_id = await store.insert_run(
                session,
                started_at_ms=summary.started_at_ms,
                finished_at_ms=summary.finished_at_ms,
                scanned=summary.scanned,
                active=len(summary.active),
                waiting=len(summary.waiting),
                rejected=len(summary.rejected),
                note=" | ".join(summary.notes),
            )
            for item in summary.opportunities:
                signal_id = await self._signal_id(session, item, expires_ms)
                stored.append(replace(item, signal_id=signal_id))
            await store.insert_opportunities(
                session, run_id, stored, created_at_ms=summary.finished_at_ms
            )
            await session.commit()
        return replace(summary, run_id=run_id, opportunities=tuple(stored))

    async def _signal_id(
        self, session: AsyncSession, item: Opportunity, expires_ms: float
    ) -> str | None:
        """One tracked signal per symbol and direction, so a scan never double counts."""
        decision = item.decision
        if decision is None or decision.candidate is None:
            return None
        open_rows = await signal_store.open_signals(session, symbol=item.symbol)
        for row in open_rows:
            if str(row["direction"]).lower() == str(decision.direction or "").lower():
                return str(row["id"])
        return await signal_store.insert_signal(
            session,
            decision,
            expires_at_ms=int(decision.at_ms + expires_ms),
        )

    async def _deliver_signals(self, summary: ScanSummary, *, now_ms: int) -> None:
        """A new ACTIVE setup goes to the operators once, as the full signal.

        The news gate runs here too: a signal the manual /signal would demote to WAIT is
        not sent as an active entry, and a feed that failed is named in the message.
        """
        if self._deliver_signal is None:
            return
        gate: tuple[str, ...] = ()
        news_note: str | None = None
        if self._news is not None:
            gate, news_note = await self._news.check(now_ms=now_ms)

        for item in summary.active:
            if item.signal_id is None or item.spec is None:
                continue
            decision = apply_news(item.spec.decision, gate)
            if decision.status != ACTIVE:
                logger.info("%s demoted by the news gate; no active signal is sent", item.symbol)
                continue
            notice = SignalNotice(
                symbol=item.symbol,
                decision=decision,
                snapshot=item.spec.snapshot,
                note=news_note,
            )
            for telegram_id in sorted(self._settings.admin_id_set):
                # Checked before sending, so a repeated scan never repeats the signal.
                async with self._session_factory() as session:
                    already = await store.alert_exists(
                        session,
                        telegram_id=telegram_id,
                        symbol=item.symbol,
                        kind=SIGNAL_SENT,
                        signal_id=item.signal_id,
                    )
                if already:
                    continue
                try:
                    await self._deliver_signal(telegram_id, notice)
                except Exception:
                    # A failed send is retried by the next scan, because nothing was recorded.
                    logger.exception("could not send the signal for %s", item.symbol)
                    continue
                async with self._session_factory() as session:
                    await store.record_alert(
                        session,
                        telegram_id=telegram_id,
                        symbol=item.symbol,
                        kind=SIGNAL_SENT,
                        signal_id=item.signal_id,
                        detail="",
                        at_ms=now_ms,
                    )

    async def _deliver(self, summary: ScanSummary, *, now_ms: int) -> None:
        if self._deliver_alert is None:
            return
        async with self._session_factory() as session:
            rows = await store.watch_rows(session)
        watchers: dict[str, list[int]] = {}
        for row in rows:
            watchers.setdefault(str(row["symbol"]), []).append(int(row["telegram_id"]))
        if not watchers:
            return

        found = alert_rules.from_scan(
            summary, watchers, near_entry_atr=self._settings.alert_near_entry_atr
        )
        for symbol in watchers:
            try:
                candles = await self._market.candles(symbol, "15m", limit=CANDLE_LIMIT)
            except MarketError as exc:
                logger.warning("tracking %s failed: %s", symbol, exc)
                continue
            async with self._session_factory() as session:
                open_rows = await signal_store.open_signals(session, symbol=symbol)
                changes = await signal_store.track(
                    session, open_rows, candles, now_ms=now_ms
                )
                await session.commit()
            symbols_by_signal = {str(row["id"]): symbol for row in open_rows}
            found.extend(
                alert_rules.from_changes(
                    changes, symbols_by_signal, watchers={symbol: watchers[symbol]}
                )
            )

        for alert in found:
            if alert.telegram_id is None:
                continue
            # Checked before sending, so a repeated scan never repeats the message.
            async with self._session_factory() as session:
                already = await store.alert_exists(
                    session,
                    telegram_id=alert.telegram_id,
                    symbol=alert.symbol,
                    kind=alert.kind,
                    signal_id=alert.signal_id,
                )
            if already:
                continue
            try:
                await self._deliver_alert(alert.telegram_id, alert)
            except Exception:
                # A failed send is retried by the next scan, because nothing was recorded.
                logger.exception("could not deliver an alert for %s", alert.symbol)
                continue
            async with self._session_factory() as session:
                await store.record_alert(
                    session,
                    telegram_id=alert.telegram_id,
                    symbol=alert.symbol,
                    kind=alert.kind,
                    signal_id=alert.signal_id,
                    detail=alert.detail,
                    at_ms=now_ms,
                )

    async def watch(self, telegram_id: int, symbol: str) -> None:
        async with self._session_factory() as session:
            await store.watch(session, telegram_id, symbol, at_ms=int(time.time() * 1000))
            await session.commit()

    async def unwatch(self, telegram_id: int, symbol: str) -> None:
        async with self._session_factory() as session:
            await store.unwatch(session, telegram_id, symbol)
            await session.commit()

    async def watchlist(self, telegram_id: int) -> list[str]:
        async with self._session_factory() as session:
            return await store.watchlist(session, telegram_id)
