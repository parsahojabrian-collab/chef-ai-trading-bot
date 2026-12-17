from __future__ import annotations

import asyncio
import logging
from dataclasses import replace

import pytest

from chef.analysis.engine import Picture, TimeframeView
from chef.analysis.structure import Zone
from chef.bot import texts
from chef.db.engine import create_session_factory
from chef.derivatives.models import DerivativesSnapshot
from chef.market import MarketUnavailable
from chef.market.models import MarketSnapshot
from chef.scanner import (
    CONFIRMED,
    NEAR_ENTRY,
    SCAN_REJECTED,
    STOP_HIT,
    MarketScanner,
    Opportunity,
    ScannerService,
    ScanSummary,
    ScanTooSoon,
    SignalNotice,
)
from chef.scanner import store
from chef.scanner.alerts import from_changes, from_scan
from chef.scanner.scanner import rank_opportunity
from chef.services.scheduler import PeriodicTask
from chef.signal_engine import ACTIVE, NO_TRADE, WAIT, Candidate, SignalDecision
from tests.conftest import ADMIN_ID, TOKEN  # noqa: F401 - keeps the settings fixture importable


def candidate(
    direction: str = "long", *, net_rr: float = 2.4, confirmations: dict[str, str] | None = None
) -> Candidate:
    return Candidate(
        direction=direction,
        entry_low=96.0,
        entry_high=98.0,
        entry_ref=97.0,
        stop_loss=95.0,
        tp1=105.0,
        tp2=110.0,
        gross_rr=2.8,
        net_rr=net_rr,
        zone_kind="ob-bull",
        trigger="دو کندل بسته ۵ دقیقه",
        confirmations=confirmations if confirmations is not None else {"ساختار": "1h"},
        blockers=(),
        invalidation=("بسته شدن زیر ۹۵",),
        opposing="سناریوی مخالف: بسته شدن زیر ۹۵",
    )


def decision(
    symbol: str = "AAAUSDT",
    *,
    status: str = ACTIVE,
    direction: str = "long",
    net_rr: float = 2.4,
    with_candidate: bool = True,
    confirmations: dict[str, str] | None = None,
    reasons: tuple[str, ...] = (),
) -> SignalDecision:
    return SignalDecision(
        symbol=symbol,
        status=status,
        direction=direction,
        candidate=candidate(direction, net_rr=net_rr, confirmations=confirmations)
        if with_candidate
        else None,
        reasons=reasons,
        at_ms=1_000,
        risk_pct=0.5,
    )


def picture(symbol: str = "AAAUSDT", *, bias: str = "up", atr: float = 2.0) -> Picture:
    view = TimeframeView("1h", "structure", bias, bias, "BOS", 55.0, 0.1, atr, 100.0, 1.0, 1.0, 60)
    return Picture(
        symbol=symbol,
        bias=bias,
        bias_sources=("4h",),
        views={"1h": view},
        zones=(Zone("support", 96.0, 98.0, 5, 0),),
        confirmations={"ساختار": "1h"},
        conflicts=(),
        invalidation=("ابطال زیر ۹۵",),
        opposing="سناریوی مخالف",
        notes=(),
        at_ms=1_000,
    )


def flow(symbol: str = "AAAUSDT") -> DerivativesSnapshot:
    return DerivativesSnapshot(
        symbol=symbol,
        fetched_at_ms=1_000,
        open_interest=1_000.0,
        oi_change_pct={"1h": 1.0, "4h": 2.0, "24h": 3.0},
        taker_buy_sell_ratio=1.2,
        book_imbalance=0.05,
    )


def snapshot(symbol: str, *, volume: float = 900_000_000.0, spread: float = 0.01) -> MarketSnapshot:
    return MarketSnapshot(
        symbol=symbol,
        mark_price=100.0,
        fetched_at_ms=1_000,
        quote_volume_24h=volume,
        spread_pct=spread,
    )


class FakeMarket:
    def __init__(self, rows: list[MarketSnapshot], *, spreads: dict[str, float] | None = None):
        self.rows = rows
        self.spreads = spreads or {}

    async def overview(self, *, limit: int = 8) -> list[MarketSnapshot]:
        return self.rows[:limit]

    async def snapshot(self, symbol: str) -> MarketSnapshot:
        return snapshot(symbol, spread=self.spreads.get(symbol, 0.01))

    async def candles(self, symbol: str, interval: str = "4h", *, limit: int = 50) -> list:
        return []


class FakeDerivatives:
    def __init__(self, found: DerivativesSnapshot | None = None) -> None:
        self._found = found

    async def snapshot(self, symbol: str) -> DerivativesSnapshot:
        if self._found is None:
            raise MarketUnavailable("derivatives are blocked from this host")
        return self._found


class FakeAnalysis:
    def build(self, symbol: str, candles: dict, *, at_ms: int, price: float | None = None) -> Picture:
        return picture(symbol)


class FakeSignals:
    def __init__(self, decisions: dict[str, SignalDecision]) -> None:
        self.decisions = decisions

    def evaluate(self, *, symbol: str, **kwargs) -> SignalDecision:
        return self.decisions[symbol]


def make_scanner(rows, decisions, **kwargs) -> MarketScanner:
    return MarketScanner(
        market=FakeMarket(rows),
        derivatives=FakeDerivatives(flow()),
        analysis=FakeAnalysis(),
        signals=FakeSignals(decisions),
        min_quote_volume=kwargs.pop("min_quote_volume", 1.0),
        **kwargs,
    )


async def test_a_low_volume_symbol_is_never_evaluated():
    market = FakeMarket([snapshot("LOWUSDT", volume=1_000.0)])
    scanner = MarketScanner(
        market=market,
        derivatives=FakeDerivatives(flow()),
        analysis=FakeAnalysis(),
        signals=FakeSignals({}),
        min_quote_volume=50_000_000.0,
    )
    summary = await scanner.scan(limit=5)
    assert summary.scanned == 0
    assert any("حجم" in note for note in summary.notes)


async def test_an_active_setup_ranks_above_a_waiting_one():
    rows = [snapshot("AAAUSDT"), snapshot("BBBUSDT")]
    decisions = {
        "AAAUSDT": decision("AAAUSDT", status=WAIT),
        "BBBUSDT": decision(
            "BBBUSDT",
            status=ACTIVE,
            confirmations={"ساختار": "1h", "مومنتوم": "RSI", "حجم و VWAP": "VWAP"},
        ),
    }
    summary = await make_scanner(rows, decisions).scan(limit=2)
    assert [item.symbol for item in summary.opportunities] == ["BBBUSDT", "AAAUSDT"]
    assert len(summary.active) == 1
    assert len(summary.waiting) == 1


async def test_a_setup_without_a_candidate_lands_in_the_rejects():
    rows = [snapshot("AAAUSDT")]
    decisions = {
        "AAAUSDT": decision(
            "AAAUSDT",
            status=NO_TRADE,
            with_candidate=False,
            reasons=("ناحیه معاملاتی هم‌جهت وجود ندارد",),
        )
    }
    summary = await make_scanner(rows, decisions).scan(limit=1)
    assert summary.opportunities == ()
    assert summary.rejected[0].reason == "ناحیه معاملاتی هم‌جهت وجود ندارد"


async def test_a_no_trade_with_a_candidate_is_rejected_too():
    rows = [snapshot("AAAUSDT")]
    decisions = {
        "AAAUSDT": decision(
            "AAAUSDT", status=NO_TRADE, net_rr=1.1, reasons=("R:R خالص 1.10 کمتر از 2 است",)
        )
    }
    summary = await make_scanner(rows, decisions).scan(limit=1)
    assert summary.opportunities == ()
    assert "R:R" in summary.rejected[0].reason


async def test_a_wide_spread_is_rejected():
    rows = [snapshot("AAAUSDT")]
    market = FakeMarket(rows, spreads={"AAAUSDT": 0.5})
    scanner = MarketScanner(
        market=market,
        derivatives=FakeDerivatives(flow()),
        analysis=FakeAnalysis(),
        signals=FakeSignals({"AAAUSDT": decision("AAAUSDT")}),
        min_quote_volume=1.0,
        max_spread_pct=0.1,
    )
    summary = await scanner.scan(limit=1)
    assert summary.opportunities == ()
    assert "اسپرد" in summary.rejected[0].reason


async def test_a_derivatives_failure_is_named_in_the_notes():
    rows = [snapshot("AAAUSDT")]
    scanner = MarketScanner(
        market=FakeMarket(rows),
        derivatives=FakeDerivatives(None),
        analysis=FakeAnalysis(),
        signals=FakeSignals({"AAAUSDT": decision("AAAUSDT", status=WAIT)}),
        min_quote_volume=1.0,
    )
    summary = await scanner.scan(limit=1)
    assert any("مشتقات در دسترس نیست" in note for note in summary.notes)


def test_more_evidence_scores_higher():
    strong = rank_opportunity(status=ACTIVE, confirmations=3, net_rr=3.0, distance_atr=0.2)
    weak = rank_opportunity(status=WAIT, confirmations=1, net_rr=1.0, distance_atr=1.5)
    assert strong > weak
    assert rank_opportunity(status=ACTIVE, confirmations=0, net_rr=None, distance_atr=None) == 1.0


def test_a_near_entry_alert_needs_a_watch_and_a_small_distance():
    summary = ScanSummary(
        started_at_ms=1_000,
        finished_at_ms=2_000,
        scanned=1,
        opportunities=(
            Opportunity("AAAUSDT", WAIT, "long", 2.4, 0.2, 2, 5.0, "دلیل", "sig1"),
        ),
    )
    alerts = from_scan(summary, {"AAAUSDT": (42,)}, near_entry_atr=0.5)
    assert [alert.kind for alert in alerts] == [NEAR_ENTRY]
    assert alerts[0].telegram_id == 42
    assert from_scan(summary, {"BBBUSDT": (42,)}, near_entry_atr=0.5) == []
    far = replace(summary.opportunities[0], distance_atr=3.0)
    assert from_scan(replace(summary, opportunities=(far,)), {"AAAUSDT": (42,)}, near_entry_atr=0.5) == []


def test_an_active_scan_is_a_confirmation_alert():
    summary = ScanSummary(
        started_at_ms=1_000,
        finished_at_ms=2_000,
        scanned=1,
        opportunities=(Opportunity("AAAUSDT", ACTIVE, "long", 2.4, 0.2, 3, 7.0, ""),),
    )
    alerts = from_scan(summary, {"AAAUSDT": (42,)}, near_entry_atr=0.5)
    assert [alert.kind for alert in alerts] == [CONFIRMED]


def test_a_tracked_stop_becomes_one_alert_per_watcher():
    alerts = from_changes(
        [{"id": "sig1", "status": "INVALIDATED"}],
        {"sig1": "AAAUSDT"},
        watchers={"AAAUSDT": (42, 7)},
    )
    assert {alert.kind for alert in alerts} == {STOP_HIT}
    assert {alert.telegram_id for alert in alerts} == {42, 7}


async def test_an_alert_is_recorded_once(engine):
    factory = create_session_factory(engine)
    async with factory() as session:
        first = await store.record_alert(
            session,
            telegram_id=42,
            symbol="AAAUSDT",
            kind=CONFIRMED,
            signal_id="sig1",
            detail="",
            at_ms=1_000,
        )
        second = await store.record_alert(
            session,
            telegram_id=42,
            symbol="AAAUSDT",
            kind=CONFIRMED,
            signal_id="sig1",
            detail="",
            at_ms=1_000,
        )
    assert first is True
    assert second is False


async def test_the_watchlist_roundtrip(engine):
    factory = create_session_factory(engine)
    async with factory() as session:
        await store.watch(session, 42, "btcusdt", at_ms=1_000)
        await store.watch(session, 42, "BTCUSDT", at_ms=2_000)
        await session.commit()
        assert await store.watchlist(session, 42) == ["BTCUSDT"]
        await store.unwatch(session, 42, "btcusdt")
        await session.commit()
        assert await store.watchlist(session, 42) == []


class StubScanner:
    def __init__(self, summary: ScanSummary) -> None:
        self.summary = summary
        self.calls = 0

    async def scan(self, *, limit: int = 10, now_ms: int | None = None) -> ScanSummary:
        self.calls += 1
        return self.summary


async def test_the_service_stores_the_run_and_refuses_a_second_scan(settings, engine):
    summary = ScanSummary(
        started_at_ms=1_000,
        finished_at_ms=2_000,
        scanned=2,
        opportunities=(Opportunity("AAAUSDT", WAIT, "long", 2.4, 0.2, 2, 5.0, "دلیل"),),
    )
    factory = create_session_factory(engine)
    service = ScannerService(
        scanner=StubScanner(summary),
        market=FakeMarket([]),
        session_factory=factory,
        settings=settings,
    )
    stored = await service.scan(deliver=False)
    assert stored.run_id
    async with factory() as session:
        run = await store.latest_run(session)
    assert run is not None
    assert run["scanned"] == 2
    assert int(run["waiting"]) == 1
    with pytest.raises(ScanTooSoon):
        await service.scan(deliver=False)


async def test_one_alert_is_sent_and_never_repeated(settings, engine):
    sent: list[tuple[int, str]] = []

    async def deliver(telegram_id: int, alert) -> None:
        sent.append((telegram_id, alert.kind))

    summary = ScanSummary(
        started_at_ms=1_000,
        finished_at_ms=2_000,
        scanned=1,
        opportunities=(Opportunity("AAAUSDT", ACTIVE, "long", 2.4, 0.2, 3, 7.0, ""),),
    )
    factory = create_session_factory(engine)
    async with factory() as session:
        await store.watch(session, 42, "AAAUSDT", at_ms=1_000)
        await session.commit()

    service = ScannerService(
        scanner=StubScanner(summary),
        market=FakeMarket([]),
        session_factory=factory,
        settings=settings,
        deliver=deliver,
    )
    await service.scan(deliver=True)
    await service.scan(force=True, deliver=True)
    assert sent == [(42, CONFIRMED)]


class OperatorSpec:
    """The parts of an Evaluation the operator delivery reads: the decision and its snapshot."""

    def __init__(self, decision: SignalDecision, symbol: str = "BTCUSDT") -> None:
        self.decision = decision
        self.snapshot = MarketSnapshot(symbol, 100.0, 1_000)


class StubNews:
    def __init__(self, *, reasons: tuple[str, ...] = (), note: str | None = None) -> None:
        self._reasons = reasons
        self._note = note

    async def check(self, *, now_ms: int) -> tuple[tuple[str, ...], str | None]:
        return self._reasons, self._note


def active_summary(status: str = ACTIVE) -> ScanSummary:
    return ScanSummary(
        started_at_ms=1_000,
        finished_at_ms=2_000,
        scanned=1,
        opportunities=(
            Opportunity(
                symbol="BTCUSDT",
                status=status,
                direction="long",
                net_rr=2.4,
                distance_atr=0.2,
                confirmations=3,
                score=7.0,
                reason="",
                spec=OperatorSpec(decision("BTCUSDT", status=status)),
            ),
        ),
    )


async def test_a_new_active_setup_reaches_the_operator_once(settings, engine):
    sent: list[tuple[int, str]] = []

    async def deliver_signal(telegram_id: int, item: SignalNotice) -> None:
        sent.append((telegram_id, item.symbol))

    service = ScannerService(
        scanner=StubScanner(active_summary()),
        market=FakeMarket([]),
        session_factory=create_session_factory(engine),
        settings=settings,
        deliver_signal=deliver_signal,
    )

    await service.scan(deliver=True)
    await service.scan(force=True, deliver=True)

    assert sent == [(ADMIN_ID, "BTCUSDT")]


async def test_a_waiting_setup_is_not_sent_as_a_signal(settings, engine):
    sent: list[tuple[int, str]] = []

    async def deliver_signal(telegram_id: int, item: SignalNotice) -> None:
        sent.append((telegram_id, item.symbol))

    service = ScannerService(
        scanner=StubScanner(active_summary(WAIT)),
        market=FakeMarket([]),
        session_factory=create_session_factory(engine),
        settings=settings,
        deliver_signal=deliver_signal,
    )

    await service.scan(deliver=True)

    assert sent == []


async def test_a_news_event_keeps_the_operator_scan_from_being_sent(settings, engine):
    sent: list[SignalNotice] = []

    async def deliver_signal(telegram_id: int, item: SignalNotice) -> None:
        sent.append(item)

    service = ScannerService(
        scanner=StubScanner(active_summary()),
        market=FakeMarket([]),
        session_factory=create_session_factory(engine),
        settings=settings,
        deliver_signal=deliver_signal,
        news=StubNews(reasons=("CPI تازه منتشر شده؛ تا آرام شدن نوسان معامله نکن",)),
    )

    await service.scan(deliver=True)

    assert sent == []


async def test_a_failed_news_check_travels_with_the_sent_signal(settings, engine):
    sent: list[SignalNotice] = []
    note = "منبع خبری در دسترس نبود (coindesk: HTTP 403)، پس گیت خبر کامل بررسی نشد"

    async def deliver_signal(telegram_id: int, item: SignalNotice) -> None:
        sent.append(item)

    service = ScannerService(
        scanner=StubScanner(active_summary()),
        market=FakeMarket([]),
        session_factory=create_session_factory(engine),
        settings=settings,
        deliver_signal=deliver_signal,
        news=StubNews(note=note),
    )

    await service.scan(deliver=True)

    assert [item.note for item in sent] == [note]


async def test_the_scheduled_scan_writes_why_it_rejected(settings, engine, caplog):
    summary = ScanSummary(
        started_at_ms=1_000,
        finished_at_ms=2_000,
        scanned=1,
        rejected=(
            Opportunity(
                symbol="BTCUSDT",
                status=SCAN_REJECTED,
                direction="long",
                net_rr=None,
                distance_atr=None,
                confirmations=0,
                score=0.0,
                reason="R:R خالص 0.36 کمتر از 2 است",
            ),
        ),
    )
    service = ScannerService(
        scanner=StubScanner(summary),
        market=FakeMarket([]),
        session_factory=create_session_factory(engine),
        settings=settings,
    )

    with caplog.at_level(logging.INFO):
        await service.auto_scan()

    assert "scheduled scan: 1 symbols, 0 active, 0 waiting, 1 rejected" in caplog.text
    assert "rejected BTCUSDT: R:R خالص 0.36 کمتر از 2 است" in caplog.text


async def test_the_scheduled_scan_line_carries_the_waiting_blocker(settings, engine, caplog):
    summary = ScanSummary(
        started_at_ms=1_000,
        finished_at_ms=2_000,
        scanned=1,
        opportunities=(
            Opportunity(
                symbol="BTCUSDT",
                status=WAIT,
                direction="long",
                net_rr=2.4,
                distance_atr=0.2,
                confirmations=3,
                score=7.0,
                reason="تأیید ورود روی ۵ دقیقه شکل نگرفته",
            ),
        ),
    )
    service = ScannerService(
        scanner=StubScanner(summary),
        market=FakeMarket([]),
        session_factory=create_session_factory(engine),
        settings=settings,
    )

    with caplog.at_level(logging.INFO):
        await service.auto_scan()

    assert (
        "scheduled scan: 1 symbols, 0 active, 1 waiting, 0 rejected | "
        "waiting BTCUSDT: تأیید ورود روی ۵ دقیقه شکل نگرفته"
    ) in caplog.text


def test_the_scan_report_never_promises_a_result(settings):
    summary = ScanSummary(
        started_at_ms=1_000, finished_at_ms=2_000, scanned=0, notes=("هیچ نمادی حجم کافی نداشت",)
    )
    text = texts.scan_text(summary, settings)
    assert "معامله نکن" in text
    assert "احتمال موفقیت نیست" in text
    assert "حجم کافی نداشت" in text


async def test_the_periodic_task_runs_and_stops():
    calls: list[int] = []

    async def action() -> None:
        calls.append(1)

    task = PeriodicTask(action=action, interval_seconds=1, name="test")
    task.start()
    await asyncio.sleep(0.05)
    await task.stop()
    assert calls == [1]
    assert task.running is False
