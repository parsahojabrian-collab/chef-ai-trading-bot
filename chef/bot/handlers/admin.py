"""/admin and the emergency stop, restricted to ADMIN_IDS."""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot import texts
from chef.bot.state import get_state
from chef.constants import FLAG_MAINTENANCE
from chef.db import repo
from chef.security import is_admin

logger = logging.getLogger(__name__)

Handler = Callable[[Update, ContextTypes.DEFAULT_TYPE], Awaitable[Any]]


def admin_only(handler: Handler) -> Handler:
    @functools.wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> Any:
        state = get_state(context.application)
        user = update.effective_user
        if user is None or not is_admin(user.id, state.settings.admin_id_set):
            logger.warning("admin command denied for user %s", user.id if user else None)
            if user is not None:
                async with state.session_factory() as session:
                    await repo.log_event(session, "admin_denied", telegram_id=user.id)
                    await session.commit()
            if update.effective_message:
                await update.effective_message.reply_text(texts.NOT_ADMIN)
            return None
        return await handler(update, context)

    return wrapper


@admin_only
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    async with state.session_factory() as session:
        users = await repo.count_users(session)
        maintenance = await repo.get_flag(session, FLAG_MAINTENANCE)
        schema = await repo.schema_version(session)
        events = await repo.recent_events(session, limit=5)
    await update.effective_message.reply_text(
        texts.admin_panel(users=users, maintenance=maintenance, schema=schema, events=events)
    )


@admin_only
async def maintenance_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    raw = context.args[0].strip().lower() if context.args else ""
    if raw not in {"on", "off"}:
        await update.effective_message.reply_text("استفاده: /maintenance on یا /maintenance off")
        return

    enabled = raw == "on"
    async with state.session_factory() as session:
        await repo.set_flag(session, FLAG_MAINTENANCE, enabled)
        await repo.log_event(
            session, "maintenance_toggled", telegram_id=update.effective_user.id, detail={"enabled": enabled}
        )
        await session.commit()
    logger.warning("maintenance mode %s by %s", "on" if enabled else "off", update.effective_user.id)
    await update.effective_message.reply_text(f"حالت تعمیر {'فعال' if enabled else 'غیرفعال'} شد.")


def register(application: Application) -> None:
    application.add_handler(CommandHandler("admin", admin_panel))
    application.add_handler(CommandHandler("maintenance", maintenance_command))
