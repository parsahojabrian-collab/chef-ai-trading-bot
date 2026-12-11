"""Pre-handler gate: rate limit, user sync, emergency stop."""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, ApplicationHandlerStop, ContextTypes, MessageHandler, filters

from chef.bot import texts
from chef.bot.state import get_state
from chef.bot.users import sync_user
from chef.constants import FLAG_MAINTENANCE, USER_KEY
from chef.db import repo

logger = logging.getLogger(__name__)


async def gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return

    if not state.limiter.allow(user.id):
        await message.reply_text(texts.RATE_LIMITED)
        raise ApplicationHandlerStop

    record = await sync_user(state, user)
    context.user_data[USER_KEY] = record["id"]

    async with state.session_factory() as session:
        maintenance = await repo.get_flag(session, FLAG_MAINTENANCE)
        if maintenance and record["role"] != "admin":
            await repo.log_event(session, "maintenance_block", telegram_id=user.id)
            await session.commit()
            await message.reply_text(texts.MAINTENANCE_USER)
            raise ApplicationHandlerStop


def register(application: Application) -> None:
    application.add_handler(MessageHandler(filters.COMMAND | filters.TEXT, gate), group=-1)
