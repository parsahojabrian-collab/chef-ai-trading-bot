"""/signal and /signals: one deterministic evaluation, then its tracking."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.market import MarketError
from chef.signal_engine import apply_news, store
from chef.signal_engine.pipeline import evaluate_symbol

logger = logging.getLogger(__name__)

DEFAULT_SYMBOL = "BTCUSDT"


async def signal_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if (
        state.market is None
        or state.derivatives is None
        or state.analysis is None
        or state.signals is None
    ):
        await update.effective_message.reply_text(
            texts.market_unavailable("موتورهای لازم برای سیگنال پیکربندی نشده‌اند")
        )
        return

    raw = context.args[0] if context.args else DEFAULT_SYMBOL
    try:
        spec = await evaluate_symbol(
            market=state.market,
            analysis=state.analysis,
            derivatives=state.derivatives,
            signals=state.signals,
            symbol=raw,
            risk_pct=state.settings.risk_per_trade_default,
            min_net_rr=state.settings.signal_min_net_rr,
            fee_rate=state.settings.risk_fee_pct / 100,
            slippage_rate=state.settings.risk_slippage_pct / 100,
        )
    except MarketError as exc:
        logger.warning("signal %s failed: %s", raw, exc)
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    decision = spec.decision
    expires_at = spec.at_ms + int(state.settings.signal_validity_hours * 3_600_000)
    tracked: list[dict[str, object]] = []
    async with state.session_factory() as session:
        open_rows = await store.open_signals(session, symbol=spec.symbol)
        tracked = await store.track(
            session, open_rows, spec.candles["15m"], now_ms=spec.at_ms
        )
        await store.insert_signal(session, decision, expires_at_ms=expires_at)
        await session.commit()

    gate: tuple[str, ...] = ()
    news_note: str | None = None
    if state.news is not None:
        gate, news_note = await state.news.check(now_ms=spec.at_ms)
    decision = apply_news(decision, gate)

    await update.effective_message.reply_text(
        texts.signal_text(decision, spec.snapshot, state.settings, tracked, news_note=news_note),
        reply_markup=ui.menu(),
    )


async def signals_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.market is None:
        await update.effective_message.reply_text(texts.market_unavailable("دیتابیس در دسترس نیست"))
        return
    async with state.session_factory() as session:
        rows = await store.recent_signals(session, limit=5)
    await update.effective_message.reply_text(texts.signal_list(rows), reply_markup=ui.menu())


def register(application: Application) -> None:
    application.add_handler(CommandHandler("signal", signal_command))
    application.add_handler(CommandHandler("signals", signals_command))
