"""Bot wiring: state, handlers, startup migrations, health endpoint, shutdown."""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine
from telegram import Update
from telegram.ext import Application, ContextTypes

from chef import __version__
from chef.bot import middleware, texts
from chef.bot.handlers import admin, core, settings_cmds, unavailable
from chef.bot.state import AppState, default_setting_values, get_state
from chef.config import Settings
from chef.constants import STATE_KEY
from chef.db import repo
from chef.db.engine import create_engine, create_session_factory
from chef.db.migrations import run_migrations
from chef.logging_setup import setup_logging
from chef.security import RateLimiter
from chef.services.health import HealthServer
from chef.services.runtime import Runtime

logger = logging.getLogger(__name__)


def build_application(settings: Settings, *, engine: AsyncEngine | None = None) -> Application:
    active_engine = engine or create_engine(settings.database_url)
    state = AppState(
        settings=settings,
        engine=active_engine,
        session_factory=create_session_factory(active_engine),
        runtime=Runtime(version=__version__),
        limiter=RateLimiter(settings.rate_limit_per_minute),
        setting_defaults=default_setting_values(settings),
    )

    application = Application.builder().token(settings.bot_token).build()
    application.bot_data[STATE_KEY] = state

    middleware.register(application)
    core.register(application)
    settings_cmds.register(application)
    admin.register(application)
    unavailable.register(application)

    application.add_error_handler(on_error)
    application.post_init = post_init
    application.post_shutdown = post_shutdown
    return application


def _probe(state: AppState):
    async def probe() -> dict[str, Any]:
        async with state.session_factory() as session:
            ok = await repo.ping(session)
        state.runtime.db_ok = ok
        return {"status": "ok" if ok else "degraded", "db": ok, "version": state.runtime.version}

    return probe


async def post_init(application: Application) -> None:
    state = get_state(application)
    await run_migrations(state.engine)
    async with state.session_factory() as session:
        state.runtime.db_ok = await repo.ping(session)
    state.health = HealthServer(state.settings.port, asyncio.get_running_loop(), _probe(state))
    state.health.start()
    logger.info(
        "CHEF %s ready (env=%s, db_ok=%s)", state.runtime.version, state.settings.environment, state.runtime.db_ok
    )


async def post_shutdown(application: Application) -> None:
    state = get_state(application)
    if state.health is not None:
        state.health.stop()
    await state.engine.dispose()


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    error = context.error
    logger.exception("unhandled handler error", exc_info=error)
    state = context.application.bot_data.get(STATE_KEY)
    if isinstance(state, AppState):
        state.runtime.last_error = type(error).__name__
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(texts.GENERIC_ERROR)
        except Exception:  # the reply itself can fail; never mask the first error
            logger.debug("could not send the error notice", exc_info=True)


def main() -> int:
    try:
        settings = Settings()
    except ValidationError as exc:
        details = "\n".join(f"- {error['loc'][0] if error['loc'] else 'config'}: {error['msg']}" for error in exc.errors())
        print(f"configuration error:\n{details}", file=sys.stderr)
        return 2

    setup_logging(settings.log_level, secrets=(settings.bot_token,))
    if settings.is_production and settings.database_url.startswith("sqlite"):
        logger.warning("production is running on sqlite; set DATABASE_URL to PostgreSQL")

    application = build_application(settings)
    logger.info("starting CHEF AI %s (env=%s)", __version__, settings.environment)
    application.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0
