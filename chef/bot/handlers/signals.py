"""/signal and /signals: deterministic setup evaluation with its tracking."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts
from chef.bot.state import get_state
from chef.market import MarketError
from chef.signal_engine import apply_news, store

logger = logging.getLogger(__name__)

DEFAULT_SYMBOL = "BTCUSDT"
INTERVALS = ("1d", "4h", "1h", "15m", "5m")
CANDLE_LIMIT = 200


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
        snapshot = await state.market.snapshot(raw)
        flow = await state.derivatives.snapshot(snapshot.symbol)
        candles = {
            interval: await state.market.candles(snapshot.symbol, interval, limit=CANDLE_LIMIT)
            for interval in INTERVALS
        }
    except MarketError as exc:
        logger.warning("signal %s failed: %s", raw, exc)
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    picture = state.analysis.build(
        snapshot.symbol, candles, at_ms=snapshot.fetched_at_ms, price=snapshot.mark_price
    )
    decision = state.signals.evaluate(
        symbol=snapshot.symbol,
        picture=picture,
        flow=flow,
        candles_by_interval=candles,
        price=snapshot.mark_price,
        at_ms=snapshot.fetched_at_ms,
        risk_pct=state.settings.risk_per_trade_default,
        min_net_rr=state.settings.signal_min_net_rr,
    )

    expires_at = snapshot.fetched_at_ms + int(state.settings.signal_validity_hours * 3_600_000)
    tracked: list[dict[str, object]] = []
    async with state.session_factory() as session:
        open_rows = await store.open_signals(session, symbol=snapshot.symbol)
        tracked = await store.track(session, open_rows, candles["15m"], now_ms=snapshot.fetched_at_ms)
        await store.insert_signal(session, decision, expires_at_ms=expires_at)
        await session.commit()

    gate: list[str] = []
    if state.news is not None:
        gate = await state.news.gate(now_ms=snapshot.fetched_at_ms)
    decision = apply_news(decision, gate)

    await update.effective_message.reply_text(
        texts.signal_text(decision, snapshot, state.settings, tracked)
    )


async def signals_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.market is None:
        await update.effective_message.reply_text(texts.market_unavailable("دیتابیس در دسترس نیست"))
        return
    async with state.session_factory() as session:
        rows = await store.recent_signals(session, limit=5)
    await update.effective_message.reply_text(texts.signal_list(rows))


def register(application: Application) -> None:
    application.add_handler(CommandHandler("signal", signal_command))
    application.add_handler(CommandHandler("signals", signals_command))
