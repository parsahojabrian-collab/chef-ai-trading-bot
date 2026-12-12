"""/start, /help, /status."""

from __future__ import annotations

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.constants import FLAG_MAINTENANCE
from chef.db import repo


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    name = (user.first_name or "").strip() if user else ""
    await update.effective_message.reply_text(
        texts.welcome(name or None), reply_markup=ui.menu()
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    await update.effective_message.reply_text(
        texts.help_text(state.settings), reply_markup=ui.menu()
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    async with state.session_factory() as session:
        db_ok = await repo.ping(session)
        users = await repo.count_users(session)
        schema = await repo.schema_version(session)
        maintenance = await repo.get_flag(session, FLAG_MAINTENANCE)
    state.runtime.db_ok = db_ok

    await update.effective_message.reply_text(
        texts.status_text(
            runtime=state.runtime,
            environment=state.settings.environment,
            db_ok=db_ok,
            schema=schema,
            users=users,
            maintenance=maintenance,
            market=state.market.status() if state.market is not None else None,
            analysis=state.analysis.status() if state.analysis is not None else None,
            derivatives=state.derivatives.status() if state.derivatives is not None else None,
            signals=state.signals.status() if state.signals is not None else None,
            risk=state.risk.status() if state.risk is not None else None,
            news=state.news.status() if state.news is not None else None,
            backtest=state.backtest.status() if state.backtest is not None else None,
            scanner=state.scanner.status() if state.scanner is not None else None,
            analyst=state.analyst.status() if state.analyst is not None else None,
        ),
        reply_markup=ui.menu(),
    )


def register(application: Application) -> None:
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("status", status_command))
