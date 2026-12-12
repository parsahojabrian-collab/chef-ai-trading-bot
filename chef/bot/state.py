"""Application state shared by the middlewares and handlers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from telegram.ext import Application

from chef.analysis import TechnicalEngine
from chef.analyst import Analyst
from chef.backtest import BacktestEngine
from chef.config import Settings
from chef.constants import STATE_KEY
from chef.derivatives import DerivativesService
from chef.market import MarketDataService
from chef.news import NewsService
from chef.risk import RiskEngine
from chef.scanner import ScannerService
from chef.security import RateLimiter
from chef.services.http_server import HttpServer
from chef.services.runtime import Runtime
from chef.services.scheduler import PeriodicTask
from chef.signal_engine import SignalEngine


@dataclass
class AppState:
    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    runtime: Runtime
    limiter: RateLimiter
    setting_defaults: dict[str, Any]
    http: HttpServer | None = field(default=None)
    market: MarketDataService | None = field(default=None)
    analysis: TechnicalEngine | None = field(default_factory=TechnicalEngine)
    derivatives: DerivativesService | None = field(default=None)
    signals: SignalEngine | None = field(default_factory=SignalEngine)
    risk: RiskEngine | None = field(default=None)
    news: NewsService | None = field(default=None)
    backtest: BacktestEngine | None = field(default_factory=BacktestEngine)
    scanner: ScannerService | None = field(default=None)
    analyst: Analyst | None = field(default=None)
    scheduler: PeriodicTask | None = field(default=None)


def default_setting_values(settings: Settings) -> dict[str, Any]:
    return {
        "risk_per_trade_pct": settings.risk_per_trade_default,
        "max_leverage": settings.default_max_leverage,
        "max_open_positions": settings.max_open_positions,
        "daily_loss_limit_pct": settings.daily_loss_limit_pct,
    }


def get_state(application: Application) -> AppState:
    state = application.bot_data.get(STATE_KEY)
    if not isinstance(state, AppState):
        raise RuntimeError("application state is not initialised")
    return state
