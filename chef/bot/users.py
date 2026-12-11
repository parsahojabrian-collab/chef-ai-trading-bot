"""User records: created on first contact, cached per chat for the request."""

from __future__ import annotations

from typing import Any

from telegram import User
from telegram.ext import ContextTypes

from chef.bot.state import AppState
from chef.constants import USER_KEY
from chef.db import repo
from chef.security import is_admin


async def sync_user(state: AppState, telegram_user: User) -> dict[str, Any]:
    role = "admin" if is_admin(telegram_user.id, state.settings.admin_id_set) else "user"
    async with state.session_factory() as session:
        record = await repo.ensure_user(
            session,
            telegram_user.id,
            username=telegram_user.username,
            first_name=telegram_user.first_name,
            role=role,
            defaults=state.setting_defaults,
        )
        await session.commit()
    return record


async def current_user_id(state: AppState, update: Any, context: ContextTypes.DEFAULT_TYPE) -> str:
    """The database id of the caller; created here if the middleware has not seen them yet."""
    cached = context.user_data.get(USER_KEY)
    if isinstance(cached, str):
        return cached
    record = await sync_user(state, update.effective_user)
    context.user_data[USER_KEY] = record["id"]
    return record["id"]
