"""/scan and /watchlist: the automatic scan and the symbols a user follows."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.market import MarketError
from chef.scanner import ScanBusy, ScanTooSoon

logger = logging.getLogger(__name__)


def normalise_symbol(raw: str) -> str:
    symbol = raw.strip().upper()
    if symbol and not symbol.endswith("USDT"):
        symbol = f"{symbol}USDT"
    return symbol


async def scan_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.scanner is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("موتور اسکن پیکربندی نشده است")
        )
        return

    limit = None
    if context.args:
        raw = context.args[0].strip()
        if not raw.isdigit():
            await update.effective_message.reply_text(texts.number_expected("/scan 10"))
            return
        limit = max(1, min(int(raw), state.settings.scan_max_symbols))

    try:
        summary = await state.scanner.scan(limit=limit)
    except ScanBusy:
        await update.effective_message.reply_text(texts.scan_busy())
        return
    except ScanTooSoon as exc:
        await update.effective_message.reply_text(texts.scan_too_soon(exc.seconds))
        return
    except MarketError as exc:
        logger.warning("scan failed: %s", exc)
        await update.effective_message.reply_text(texts.market_unavailable(str(exc)))
        return

    await update.effective_message.reply_text(
        texts.scan_text(summary, state.settings), reply_markup=ui.menu()
    )


async def watchlist_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.scanner is None:
        await update.effective_message.reply_text(
            texts.market_unavailable("موتور اسکن پیکربندی نشده است")
        )
        return

    telegram_id = update.effective_user.id
    args = [arg.strip() for arg in context.args if arg.strip()]
    if not args:
        symbols = await state.scanner.watchlist(telegram_id)
        await update.effective_message.reply_text(
            texts.watchlist_text(symbols), reply_markup=ui.menu()
        )
        return

    action = args[0].lower()
    if action not in {"add", "remove"} or len(args) < 2:
        await update.effective_message.reply_text(texts.watchlist_usage())
        return

    symbol = normalise_symbol(args[1])
    if action == "add":
        await state.scanner.watch(telegram_id, symbol)
        await update.effective_message.reply_text(texts.watch_added(symbol))
        return
    await state.scanner.unwatch(telegram_id, symbol)
    await update.effective_message.reply_text(texts.watch_removed(symbol))


def register(application: Application) -> None:
    application.add_handler(CommandHandler("scan", scan_command))
    application.add_handler(CommandHandler("watchlist", watchlist_command))
