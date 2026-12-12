"""/news: fresh items from the public feeds, each with its source and time."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.news import feeds

logger = logging.getLogger(__name__)


async def news_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.news is None or state.market is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("موتور اخبار پیکربندی نشده است")
        )
        return

    raw_symbol = context.args[0] if context.args else None
    symbol = raw_symbol.upper() if raw_symbol else None
    if symbol and not symbol.endswith("USDT"):
        symbol = f"{symbol}USDT"

    now_ms = state.market.status()["last_ok_ms"]
    if now_ms is None:
        now_ms = state.runtime.started_at.timestamp() * 1000
        now_ms = int(now_ms)
    try:
        await state.news.refresh(now_ms=now_ms)
    except feeds.NewsError as exc:
        logger.warning("news refresh failed: %s", exc)
        await update.effective_message.reply_text(texts.news_unavailable(str(exc)))
        return

    items = await state.news.latest(now_ms=now_ms, symbol=symbol, limit=8)
    etf_note, unlock_note = state.news.unavailable_notes()
    await update.effective_message.reply_text(
        texts.news_text(items, symbol=symbol, etf_note=etf_note, unlock_note=unlock_note),
        reply_markup=ui.menu(),
    )


def register(application: Application) -> None:
    application.add_handler(CommandHandler("news", news_command))
