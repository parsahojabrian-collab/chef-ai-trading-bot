"""Bot wiring: state, handlers, startup migrations, the http server and both run modes."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine
from telegram import LinkPreviewOptions, Update
from telegram.constants import ParseMode
from telegram.error import InvalidToken, NetworkError, TimedOut
from telegram.ext import Application, ContextTypes, Defaults

from chef import __version__
from chef.analysis import TechnicalEngine
from chef.analyst import Analyst, AnalystTools
from chef.bot import middleware, texts, ui
from chef.bot.handlers import (
    admin,
    analysis,
    analyst,
    backtest,
    core,
    dev,
    flow,
    market,
    nav,
    news,
    position,
    scanner,
    settings_cmds,
    signals,
)
from chef.bot.state import AppState, default_setting_values, get_state
from chef.config import Settings
from chef.constants import STATE_KEY
from chef.db import repo
from chef.db.engine import create_engine, create_session_factory
from chef.db.migrations import run_migrations
from chef.derivatives import DerivativesService
from chef.logging_setup import setup_logging
from chef.market import BinanceFuturesClient, MarketDataService
from chef.news import NewsService
from chef.risk import RiskEngine
from chef.scanner import Alert, MarketScanner, ScannerService, SignalNotice
from chef.security import RateLimiter
from chef.services.http_server import HttpServer
from chef.services.runtime import Runtime
from chef.services.scheduler import PeriodicTask
from chef.signal_engine import SignalEngine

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

    builder = Application.builder().token(settings.bot_token)
    # Every text leaves `chef.bot.texts` as HTML, and a link preview would cover the card.
    builder = builder.defaults(
        Defaults(parse_mode=ParseMode.HTML, link_preview_options=LinkPreviewOptions(is_disabled=True))
    )
    if settings.telegram_proxy:
        builder = builder.proxy(settings.telegram_proxy).get_updates_proxy(settings.telegram_proxy)
    if settings.webhook_enabled:
        # Updates arrive over http; a polling updater would only compete for them.
        builder = builder.updater(None)
    application = builder.build()
    application.bot_data[STATE_KEY] = state

    client = BinanceFuturesClient(
        base_url=settings.market_base_url,
        timeout=settings.market_timeout_seconds,
        proxy=settings.market_proxy_url or None,
        max_weight_1m=settings.market_max_weight_1m,
    )
    state.market = MarketDataService(
        client=client,
        session_factory=state.session_factory,
        max_age_seconds=settings.market_snapshot_max_age_seconds,
    )
    # The scanner and the analyst share the same engines the commands use.
    analysis_engine = state.analysis or TechnicalEngine()
    signals_engine = state.signals or SignalEngine()
    state.analysis = analysis_engine
    state.signals = signals_engine
    state.derivatives = DerivativesService(
        client=client,
        session_factory=state.session_factory,
        depth_limit=settings.derivatives_depth_limit,
        thin_book_usdt=settings.derivatives_thin_book_usdt,
    )
    state.risk = RiskEngine(session_factory=state.session_factory, settings=settings)
    state.news = NewsService(
        session_factory=state.session_factory,
        max_age_hours=settings.news_max_age_hours,
        event_window_minutes=settings.news_event_window_minutes,
        timeout_seconds=settings.news_timeout_seconds,
        proxy=settings.market_proxy_url or None,
    )
    state.scanner = ScannerService(
        scanner=MarketScanner(
            market=state.market,
            derivatives=state.derivatives,
            analysis=analysis_engine,
            signals=signals_engine,
            risk_pct=settings.risk_per_trade_default,
            min_net_rr=settings.signal_min_net_rr,
            min_quote_volume=settings.scan_min_quote_volume,
            max_spread_pct=settings.scan_max_spread_pct,
            fee_rate=settings.risk_fee_pct / 100,
            slippage_rate=settings.risk_slippage_pct / 100,
        ),
        market=state.market,
        session_factory=state.session_factory,
        settings=settings,
        deliver=_alert_sender(application),
        deliver_signal=_signal_sender(application),
        news=state.news,
    )
    state.analyst = Analyst(
        tools=AnalystTools(
            market=state.market,
            analysis=analysis_engine,
            derivatives=state.derivatives,
            signals=signals_engine,
            news=state.news,
            risk=state.risk,
            scanner=state.scanner,
            session_factory=state.session_factory,
            settings=settings,
        ),
        session_factory=state.session_factory,
        settings=settings,
    )

    middleware.register(application)
    core.register(application)
    market.register(application)
    analysis.register(application)
    flow.register(application)
    signals.register(application)
    position.register(application)
    news.register(application)
    backtest.register(application)
    scanner.register(application)
    analyst.register(application)
    nav.register(application)
    dev.register(application)
    settings_cmds.register(application)
    admin.register(application)

    application.add_error_handler(on_error)
    application.post_init = post_init
    application.post_shutdown = post_shutdown
    return application


def _alert_sender(application: Application):
    async def deliver(telegram_id: int, alert: Alert) -> None:
        await application.bot.send_message(chat_id=telegram_id, text=texts.alert_text(alert))

    return deliver


def _signal_sender(application: Application):
    """A new ACTIVE setup discovered by the scan arrives as the full signal."""

    async def deliver(telegram_id: int, notice: SignalNotice) -> None:
        state = get_state(application)
        await application.bot.send_message(
            chat_id=telegram_id,
            text=texts.signal_text(
                notice.decision,
                notice.snapshot,
                state.settings,
                news_note=notice.note,
            ),
            reply_markup=ui.menu(),
        )

    return deliver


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

    webhook = state.settings.webhook_enabled
    state.http = HttpServer(
        port=state.settings.port,
        application=application,
        probe=_probe(state),
        webhook_path=state.settings.webhook_path if webhook else None,
        webhook_secret=state.settings.webhook_secret if webhook else None,
    )
    await state.http.start()

    if state.scanner is not None and state.settings.scan_auto_enabled:
        state.scheduler = PeriodicTask(
            action=state.scanner.auto_scan,
            interval_seconds=state.settings.scan_interval_minutes * 60,
            name="chef-scan",
        )
        state.scheduler.start()

    logger.info(
        "CHEF %s ready (env=%s, db_ok=%s, mode=%s, auto_scan=%s)",
        state.runtime.version,
        state.settings.environment,
        state.runtime.db_ok,
        "webhook" if webhook else "polling",
        state.settings.scan_auto_enabled,
    )


async def post_shutdown(application: Application) -> None:
    state = get_state(application)
    if state.scheduler is not None:
        await state.scheduler.stop()
    if state.http is not None:
        await state.http.stop()
    if state.news is not None:
        await state.news.close()
    if state.market is not None:
        await state.market.close()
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


async def run_webhook(settings: Settings, application: Application) -> None:
    """Serve updates over http and register the address with Telegram."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signal_name, stop.set)
        except NotImplementedError:  # platform without signal handlers
            pass

    async with application:
        await application.start()
        await application.bot.set_webhook(
            url=settings.webhook_url,
            secret_token=settings.webhook_secret,
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=False,
        )
        logger.info("webhook registered: %s", settings.webhook_url)
        await stop.wait()
        logger.info("shutdown signal received, closing")


def main() -> int:
    try:
        settings = Settings()
    except ValidationError as exc:
        details = "\n".join(f"- {error['loc'][0] if error['loc'] else 'config'}: {error['msg']}" for error in exc.errors())
        print(f"configuration error:\n{details}", file=sys.stderr)
        return 2

    setup_logging(settings.log_level, secrets=(settings.bot_token, settings.webhook_secret))
    logger.info(
        "telegram proxy: %s", "configured" if settings.telegram_proxy else "not configured"
    )
    if settings.is_production and settings.database_url.startswith("sqlite"):
        logger.warning("production is running on sqlite; set DATABASE_URL to PostgreSQL")

    application = build_application(settings)
    logger.info("starting CHEF AI %s (env=%s)", __version__, settings.environment)
    try:
        if settings.webhook_enabled:
            asyncio.run(run_webhook(settings, application))
        else:
            # The bootstrapping calls have no retry by default, and through a proxy the
            # first getMe can lose a race with the proxy coming up.
            application.run_polling(
                allowed_updates=Update.ALL_TYPES, bootstrap_retries=3
            )
    except InvalidToken:
        logger.error("Telegram rejected BOT_TOKEN; take the current token from @BotFather")
        return 2
    except (NetworkError, TimedOut) as exc:
        hint = (
            "TELEGRAM_PROXY is set but it did not work; check the proxy and retry"
            if settings.telegram_proxy
            else "set TELEGRAM_PROXY to a proxy that works here, or run the bot on a host that "
            "can reach it"
        )
        logger.error(
            "cannot reach api.telegram.org: %s. This host has no working outbound route to "
            "Telegram: %s.",
            exc,
            hint,
        )
        return 3
    return 0
