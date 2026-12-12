"""The buttons under every main message: the same screens, without typing."""

from __future__ import annotations

from types import SimpleNamespace

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, ContextTypes

from chef.bot import ui
from chef.bot.handlers import core, market, news, position, scanner, settings_cmds, signals

ROUTES = {
    "MARKET": market.market_command,
    "SCAN": scanner.scan_command,
    "SIGNALS": signals.signals_command,
    "POSITION": position.position_command,
    "NEWS": news.news_command,
    "STATUS": core.status_command,
    "WATCH": scanner.watchlist_command,
    "SETTINGS": settings_cmds.show_settings,
    "HELP": core.help_command,
}


async def navigate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A button runs the handler its command runs, and edits the screen in place."""
    query = update.callback_query
    if query is None:
        return
    try:
        await query.answer()
    except BadRequest:  # a click too old for Telegram to answer
        return
    if query.message is None:
        return
    handler = ROUTES.get((query.data or "").partition(":")[2])
    if handler is None:
        return
    if getattr(context, "args", None) is None:
        # A button carries no arguments; the handlers read them when a command brings some.
        try:
            context.args = []
        except AttributeError:  # a context that does not take an override
            pass
    await handler(
        SimpleNamespace(
            effective_message=ui.Screen(query.message), effective_user=query.from_user
        ),
        context,
    )


def register(application: Application) -> None:
    application.add_handler(CallbackQueryHandler(navigate, pattern=r"^nav:"))

