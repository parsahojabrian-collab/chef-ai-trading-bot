"""/market, /btc, /eth, /analyze: real Binance USD-M data, with its fetch time."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts
from chef.bot.state import get_state
from chef.market import MarketError

logger = logging.getLogger(__name__)

NO_ENGINE = "موتور داده بازار پیکربندی نشده است"


async def market_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.market is None:
        await update.effective_message.reply_text(texts.market_unavailable(NO_ENGINE))
        return
    try:
        rows = await state.market.overview(limit=state.settings.market_top_symbols)
    except MarketError as exc:
        logger.warning("market overview failed: %s", exc)
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    fetched_at = rows[0].fetched_at_ms if rows else 0
    await update.effective_message.reply_text(texts.market_overview(rows, fetched_at_ms=fetched_at))


async def _asset(update: Update, context: ContextTypes.DEFAULT_TYPE, symbol: str) -> None:
    state = get_state(context.application)
    if state.market is None:
        await update.effective_message.reply_text(texts.market_unavailable(NO_ENGINE))
        return
    try:
        snapshot = await state.market.snapshot(symbol)
        candles = await state.market.candles(symbol, "4h", limit=3)
    except MarketError as exc:
        logger.warning("%s failed: %s", symbol, exc)
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    if not await state.market.fresh(snapshot):
        await update.effective_message.reply_text(texts.market_unavailable("داده دریافتی تازه نیست"))
        return
    await update.effective_message.reply_text(texts.market_asset(snapshot, candles))


async def btc_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _asset(update, context, "BTCUSDT")


async def eth_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _asset(update, context, "ETHUSDT")


async def analyze_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.effective_message.reply_text("استفاده: /analyze BTCUSDT")
        return

    state = get_state(context.application)
    if state.market is None:
        await update.effective_message.reply_text(texts.market_unavailable(NO_ENGINE))
        return

    symbol = context.args[0]
    try:
        info = await state.market.symbol_info(symbol)
        snapshot = await state.market.snapshot(symbol)
        candles = await state.market.candles(symbol, "4h", limit=10)
    except MarketError as exc:
        logger.warning("analyze %s failed: %s", symbol, exc)
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    await update.effective_message.reply_text(
        texts.market_analysis(snapshot.symbol, info, snapshot, candles)
    )


def register(application: Application) -> None:
    application.add_handler(CommandHandler("market", market_command))
    application.add_handler(CommandHandler("btc", btc_command))
    application.add_handler(CommandHandler("eth", eth_command))
    application.add_handler(CommandHandler("analyze", analyze_command))
