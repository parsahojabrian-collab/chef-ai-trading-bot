"""The buttons under every main message: the same screens, without typing."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, ContextTypes

from chef.bot import ui
from chef.bot.handlers import (
    analyst,
    core,
    market,
    news,
    position,
    scanner,
    settings_cmds,
    signals,
)

ROUTES = {
    "MARKET": market.market_command,
    "SCAN": scanner.scan_command,
    "SIGNALS": signals.signals_command,
    "POSITION": position.position_command,
    "NEWS": news.news_command,
    "ANALYST": analyst.home_command,
    "STATUS": core.status_command,
    "WATCH": scanner.watchlist_command,
    "SETTINGS": settings_cmds.show_settings,
    "HELP": core.help_command,
    "HOME": core.start,
}


async def _clicked(update: Update) -> tuple[Any, SimpleNamespace] | None:
    """The clicked query and a stand-in update that edits the screen in place."""
    query = update.callback_query
    if query is None:
        return None
    try:
        await query.answer()
    except BadRequest:  # a click too old for Telegram to answer
        return None
    if query.message is None:
        return None
    return query, SimpleNamespace(
        effective_message=ui.Screen(query.message), effective_user=query.from_user
    )


async def navigate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A button runs the handler its command runs, and edits the screen in place."""
    clicked = await _clicked(update)
    if clicked is None:
        return
    query, screen = clicked
    handler = ROUTES.get((query.data or "").partition(":")[2])
    if handler is None:
        return
    # A button carries no arguments; the handlers read them when a command brings some.
    await _with_args(handler, screen, context, [])


async def answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A one-tap question for the analyst; the key names it in `texts.ANALYST_QUESTIONS`."""
    clicked = await _clicked(update)
    if clicked is None:
        return
    query, screen = clicked
    await _with_args(
        analyst.prompt_command, screen, context, [(query.data or "").partition(":")[2]]
    )


async def _with_args(
    handler: Any, screen: SimpleNamespace, context: ContextTypes.DEFAULT_TYPE, args: list[str]
) -> None:
    try:
        context.args = args
    except AttributeError:  # a context that does not take an override
        pass
    await handler(screen, context)


def register(application: Application) -> None:
    application.add_handler(CallbackQueryHandler(navigate, pattern=r"^nav:"))
    application.add_handler(CallbackQueryHandler(answer, pattern=r"^ask:"))


