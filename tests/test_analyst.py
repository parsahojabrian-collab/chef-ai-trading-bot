from __future__ import annotations

from types import SimpleNamespace

import pytest

from chef.analyst import Analyst, AnalystAnswer, contradictions, intents, memory, missing_data
from chef.analyst.store import alert_counts, position_counts, signal_counts
from chef.analyst.tools import ToolResult
from chef.bot import middleware, texts
from chef.bot.handlers import analyst as analyst_handler
from chef.bot.state import AppState, default_setting_values
from chef.constants import STATE_KEY
from chef.db.engine import create_session_factory
from chef.derivatives.models import DerivativesSnapshot
from chef.analysis.engine import Picture, TimeframeView
from chef.analysis.structure import Zone
from chef.market.models import MarketSnapshot
from chef.scanner import Opportunity, ScanSummary
from chef.security import RateLimiter
from chef.services.runtime import Runtime
from chef.signal_engine import (
    ACTIVE,
    NO_TRADE,
    WAIT,
    Candidate,
    Evaluation,
    SignalDecision,
)


def candidate(direction: str = "long", *, net_rr: float = 2.4) -> Candidate:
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
        confirmations={"ساختار": "1h", "مومنتوم": "RSI/MACD"},
        blockers=(),
        invalidation=("بسته شدن زیر ۹۵",),
        opposing="سناریوی مخالف: بسته شدن زیر ۹۵",
    )


def evaluation(
    symbol: str = "BTCUSDT",
    *,
    status: str = ACTIVE,
    bias: str = "up",
    flow: DerivativesSnapshot | None = None,
    conflicts: tuple[str, ...] = (),
) -> Evaluation:
    view = TimeframeView("1h", "structure", bias, bias, "BOS", 55.0, 0.1, 2.0, 100.0, 1.0, 1.0, 60)
    return Evaluation(
        symbol=symbol,
        snapshot=MarketSnapshot(
            symbol=symbol, mark_price=100.0, fetched_at_ms=1_000, price_change_pct_24h=1.5
        ),
        candles={},
        picture=Picture(
            symbol=symbol,
            bias=bias,
            bias_sources=("4h",),
            views={"1h": view},
            zones=(Zone("support", 96.0, 98.0, 5, 0),),
            confirmations={"ساختار": "1h"},
            conflicts=conflicts,
            invalidation=("ابطال زیر ۹۵",),
            opposing="سناریوی مخالف: بسته شدن زیر ۹۵",
            notes=(),
            at_ms=1_000,
        ),
        flow=flow,
        decision=SignalDecision(
            symbol=symbol,
            status=status,
            direction="long",
            candidate=candidate(),
            reasons=() if status == ACTIVE else ("دلیل وضعیت",),
            at_ms=1_000,
            risk_pct=0.5,
        ),
    )


def taker_flow(ratio: float) -> DerivativesSnapshot:
    return DerivativesSnapshot(
        symbol="BTCUSDT", fetched_at_ms=1_000, taker_buy_sell_ratio=ratio, oi_change_pct={}
    )


class FakeTools:
    def __init__(
        self,
        *,
        spec: Evaluation | None = None,
        error: str | None = None,
        gate: tuple[str, ...] = (),
        scan: ScanSummary | None = None,
        stats: dict | None = None,
        report: dict | None = None,
        plan=None,
        limits: tuple[str, ...] = (),
        symbols: tuple[str, ...] = (),
    ) -> None:
        self.spec = spec
        self.error = error
        self.gate = gate
        self.scan_summary = scan
        self.stats = stats or {}
        self.report_data = report or {}
        self.plan_result = plan
        self.limits = limits
        self.symbols = symbols
        self.calls: list[str] = []

    async def evaluate(self, symbol: str) -> ToolResult:
        self.calls.append(f"evaluate:{symbol}")
        if self.error:
            return ToolResult("evaluate", False, error=self.error)
        return ToolResult("evaluate", True, {"evaluation": self.spec})

    async def news(self, symbol: str | None, *, now_ms: int) -> ToolResult:
        self.calls.append("news")
        return ToolResult("news", True, {"items": (), "gate": self.gate})

    async def scan(self) -> ToolResult:
        self.calls.append("scan")
        if self.scan_summary is None:
            return ToolResult("scan", False, error="اسکن ممکن نشد")
        return ToolResult("scan", True, {"summary": self.scan_summary})

    async def overview(self) -> ToolResult:
        self.calls.append("overview")
        return ToolResult(
            "overview",
            True,
            {"rows": [MarketSnapshot("BTCUSDT", 100.0, 1_000, price_change_pct_24h=1.5)]},
        )

    async def last_scan(self) -> ToolResult:
        self.calls.append("last_scan")
        return ToolResult("last_scan", False, error="هنوز اسکنی ثبت نشده است")

    async def performance(self, telegram_id: int) -> ToolResult:
        self.calls.append("performance")
        return ToolResult("performance", True, {"stats": self.stats})

    async def plan(self, *, telegram_id: int, user_id: str, spec: Evaluation) -> ToolResult:
        self.calls.append("plan")
        if self.plan_result is None:
            return ToolResult("plan", False, error="محاسبه نشد")
        return ToolResult("plan", True, {"plan": self.plan_result, "limits": self.limits})

    async def report(self, *, since_ms: int) -> ToolResult:
        self.calls.append("report")
        return ToolResult("report", True, dict(self.report_data))

    async def watchlist(self, telegram_id: int) -> ToolResult:
        self.calls.append("watchlist")
        return ToolResult("watchlist", True, {"symbols": self.symbols})


def make_analyst(settings, engine, tools: FakeTools) -> Analyst:
    return Analyst(tools=tools, session_factory=create_session_factory(engine), settings=settings)


def test_a_question_about_signals_is_understood():
    parsed = intents.parse("الان سیگنال داریم؟")
    assert parsed.name == intents.SIGNAL
    assert parsed.symbol is None


def test_a_persian_name_becomes_an_exchange_symbol():
    assert intents.parse("بیت کوین رو تحلیل کن").symbol == "BTCUSDT"
    assert intents.parse("اتریوم چطوره").symbol == "ETHUSDT"


def test_each_family_of_question_is_named():
    assert intents.parse("خبر چی؟").name == intents.NEWS
    assert intents.parse("گزارش هفتگی").window == "weekly"
    assert intents.parse("حجم بیت کوین چقدر باشه").name == intents.RISK
    assert intents.parse("عملکردت چطور بوده؟").name == intents.PERFORMANCE
    assert intents.parse("سلام").name == intents.UNKNOWN


async def test_a_question_without_a_symbol_scans_the_market(settings, engine):
    summary = ScanSummary(
        started_at_ms=1_000,
        finished_at_ms=2_000,
        scanned=3,
        opportunities=(Opportunity("AAAUSDT", ACTIVE, "long", 2.4, 0.2, 3, 7.0, ""),),
    )
    tools = FakeTools(scan=summary)
    answer = await make_analyst(settings, engine, tools).answer(
        "الان سیگنال داریم؟", telegram_id=42, user_id="u1", now_ms=5_000
    )
    assert answer.scan is not None
    assert "AAAUSDT" in texts.analyst_text(answer, settings)


async def test_a_symbol_question_answers_with_levels_from_the_engine(settings, engine):
    tools = FakeTools(spec=evaluation())
    answer = await make_analyst(settings, engine, tools).answer(
        "بیت کوین رو تحلیل کن", telegram_id=42, user_id="u1", now_ms=5_000
    )
    text = texts.analyst_text(answer, settings)
    assert answer.symbol == "BTCUSDT"
    assert "سناریوی LONG" in text
    assert "حد ضرر" in text
    assert "ابزارهای استفاده‌شده" in text
    assert "مدل زبانی" in text


async def test_missing_data_is_named_instead_of_a_conclusion(settings, engine):
    tools = FakeTools(error="fapi: HTTP 451")
    answer = await make_analyst(settings, engine, tools).answer(
        "BTCUSDT چطوره", telegram_id=42, user_id="u1", now_ms=5_000
    )
    assert answer.evaluation is None
    assert any("451" in item for item in answer.missing)
    assert "داده کافی نداشتم" in texts.analyst_text(answer, settings)


def test_contradictions_name_the_disagreeing_data():
    spec = evaluation(flow=taker_flow(0.8), conflicts=("ساختار 1h مخالف جهت کلان است (down)",))
    items = contradictions(spec, ("CPI تازه منتشر شده",))
    assert any("Taker" in item for item in items)
    assert any("مخالف" in item for item in items)
    assert any("CPI" in item for item in items)


def test_missing_data_lists_the_absent_derivatives():
    assert any("مشتقات" in item for item in missing_data(evaluation(flow=None)))


async def test_sizing_is_refused_when_the_setup_is_not_active(settings, engine):
    tools = FakeTools(spec=evaluation(status=WAIT))
    answer = await make_analyst(settings, engine, tools).answer(
        "ریسک بیت کوین چقدر باشه؟", telegram_id=42, user_id="u1", now_ms=5_000
    )
    assert answer.plan is None
    assert any("ACTIVE" in item for item in answer.limit_reasons)
    assert "plan" not in tools.calls


async def test_sizing_is_a_preview_and_never_a_stored_position(settings, engine):
    plan = SimpleNamespace(
        status="OK", quantity=0.01, notional=1_000.0, margin=200.0, max_loss=50.0, reasons=()
    )
    tools = FakeTools(spec=evaluation(), plan=plan)
    answer = await make_analyst(settings, engine, tools).answer(
        "حجم بیت کوین چقدر؟", telegram_id=42, user_id="u1", now_ms=5_000
    )
    assert answer.plan is plan
    assert "plan" in tools.calls
    assert "پیش‌نمایش" in texts.analyst_text(answer, settings)


async def test_the_symbol_from_the_last_message_is_reused(settings, engine):
    factory = create_session_factory(engine)
    async with factory() as session:
        await memory.remember(
            session, 42, role="user", text="بیت کوین", at_ms=1_000, symbol="BTCUSDT"
        )
        await session.commit()

    tools = FakeTools(spec=evaluation())
    answer = await make_analyst(settings, engine, tools).answer(
        "ریسکش چقدره؟", telegram_id=42, user_id="u1", now_ms=5_000
    )
    assert answer.symbol == "BTCUSDT"
    assert "evaluate:BTCUSDT" in tools.calls
    assert answer.note is not None and "پیام قبلی" in answer.note


async def test_memory_is_trimmed(engine):
    factory = create_session_factory(engine)
    async with factory() as session:
        for index in range(10):
            await memory.remember(
                session, 42, role="user", text=f"q{index}", at_ms=1_000 + index
            )
        await session.commit()
        await memory.trim(session, 42, keep=4)
        await session.commit()
        rows = await memory.recent(session, 42, limit=20)
    assert len(rows) == 4


async def test_the_report_counts_only_recorded_rows(engine):
    factory = create_session_factory(engine)
    async with factory() as session:
        assert await signal_counts(session, since_ms=0) == {}
        assert (await position_counts(session, since_ms=0))["trades"] == 0
        assert await alert_counts(session, since_ms=0) == {}


def test_the_report_never_hides_an_empty_section():
    text = texts.report_text(
        {
            "label": "هفتگی",
            "since_ms": 0,
            "at_ms": 1_000,
            "signals": {"WAIT": 2},
            "positions": {"trades": 1, "wins": 1, "pnl": 12.5},
            "alerts": {},
        }
    )
    assert "WAIT: 2" in text
    assert "هشداری در این بازه ارسال نشده" in text
    assert "دستکاری" in text


async def test_the_report_is_built_from_the_stored_counts(settings, engine):
    tools = FakeTools(
        report={"signals": {"WAIT": 1}, "positions": {"trades": 0}, "alerts": {}}
    )
    answer = await make_analyst(settings, engine, tools).report(
        "weekly", telegram_id=42, now_ms=5_000
    )
    text = texts.analyst_text(answer, settings)
    assert "هفتگی" in text
    assert "WAIT: 1" in text


def test_the_help_lists_what_it_can_be_asked():
    text = texts.analyst_text(AnalystAnswer(intent="help", at_ms=0), _settings())
    assert "/ask" in text
    assert "سیگنال" in text


def _settings():
    from chef.config import Settings

    return Settings(_env_file=None, bot_token="123456789:" + "A" * 35, admin_ids="1")


class FakeUser:
    def __init__(self, telegram_id: int = 42) -> None:
        self.id = telegram_id
        self.username = f"user{telegram_id}"
        self.first_name = "Tester"


class FakeMessage:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.text = "بیت کوین رو تحلیل کن"

    async def reply_text(self, text: str, **kwargs) -> None:
        self.sent.append(text)


def make_context(state: AppState):
    application = SimpleNamespace(bot_data={STATE_KEY: state})
    return SimpleNamespace(application=application, args=[], user_data={})


class FakeAnalyst:
    def __init__(self, answer: AnalystAnswer) -> None:
        self.answer_value = answer
        self.questions: list[str] = []

    async def answer(self, question: str, *, telegram_id: int, user_id: str) -> AnalystAnswer:
        self.questions.append(question)
        return self.answer_value


@pytest.fixture
def state(settings, engine) -> AppState:
    return AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(100),
        setting_defaults=default_setting_values(settings),
    )


async def test_free_text_goes_to_the_analyst(state):
    state.analyst = FakeAnalyst(AnalystAnswer(intent="help", at_ms=0))
    message = FakeMessage()
    update = SimpleNamespace(effective_user=FakeUser(), effective_message=message)
    context = make_context(state)

    await middleware.gate(update, context)
    await analyst_handler.on_text(update, context)

    assert state.analyst.questions == ["بیت کوین رو تحلیل کن"]
    assert "/ask" in message.sent[-1]


async def test_free_text_without_an_analyst_points_at_help(state):
    message = FakeMessage()
    update = SimpleNamespace(effective_user=FakeUser(), effective_message=message)
    context = make_context(state)

    await middleware.gate(update, context)
    await analyst_handler.on_text(update, context)

    assert "/help" in message.sent[-1]
