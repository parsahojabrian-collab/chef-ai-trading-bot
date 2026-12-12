"""/flow: open interest, funding, taker flow, CVD and the order book next to price."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.market import MarketError

logger = logging.getLogger(__name__)

DEFAULT_SYMBOL = "BTCUSDT"


async def flow_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.market is None or state.derivatives is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("موتور داده یا مشتقات پیکربندی نشده است")
        )
        return

    raw = context.args[0] if context.args else DEFAULT_SYMBOL
    try:
        snapshot = await state.market.snapshot(raw)
        flow = await state.derivatives.snapshot(snapshot.symbol)
    except MarketError as exc:
        logger.warning("flow %s failed: %s", raw, exc)
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    await update.effective_message.reply_text(
        texts.flow_text(flow, snapshot, state.derivatives.liquidation_note()),
        reply_markup=ui.menu(),
    )


def register(application: Application) -> None:
    application.add_handler(CommandHandler("flow", flow_command))
