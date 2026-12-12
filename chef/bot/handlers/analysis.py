"""/analyze: market data plus the multi-timeframe technical picture."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.market import MarketError

logger = logging.getLogger(__name__)

INTERVALS = ("1d", "4h", "1h", "15m", "5m")
CANDLE_LIMIT = 200


async def analyze_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.effective_message.reply_text("استفاده: /analyze BTCUSDT")
        return

    state = get_state(context.application)
    if state.market is None or state.analysis is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("موتور داده یا تحلیل پیکربندی نشده است")
        )
        return

    raw = context.args[0]
    try:
        info = await state.market.symbol_info(raw)
        snapshot = await state.market.snapshot(info.symbol)
        candles = {
            interval: await state.market.candles(info.symbol, interval, limit=CANDLE_LIMIT)
            for interval in INTERVALS
        }
    except MarketError as exc:
        logger.warning("analyze %s failed: %s", raw, exc)
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    picture = state.analysis.build(
        info.symbol, candles, at_ms=snapshot.fetched_at_ms, price=snapshot.mark_price
    )
    await update.effective_message.reply_text(
        texts.market_analysis(info.symbol, info, snapshot, candles.get("4h", []))
        + "\n\n"
        + texts.technical_analysis(picture),
        reply_markup=ui.menu(),
    )


def register(application: Application) -> None:
    application.add_handler(CommandHandler("analyze", analyze_command))
