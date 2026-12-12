"""Application configuration: every value comes from the environment."""

from __future__ import annotations

import re

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str
    admin_ids: str = ""
    database_url: str = "sqlite+aiosqlite:///./chef.db"
    environment: str = "development"
    log_level: str = "INFO"
    port: int = Field(8082, ge=1, le=65535)

    risk_per_trade_default: float = Field(0.5, gt=0, le=1.0)
    max_risk_per_trade: float = Field(1.0, gt=0, le=1.0)
    default_max_leverage: int = Field(5, ge=1, le=5)
    max_open_positions: int = Field(3, ge=1, le=10)
    daily_loss_limit_pct: float = Field(3.0, gt=0, le=10.0)

    rate_limit_per_minute: int = Field(20, ge=1, le=600)

    # Outbound proxy for Telegram calls, for hosts that cannot reach api.telegram.org directly.
    telegram_proxy: str = ""

    # Phase 2: Binance USD-M Futures public market data.
    market_base_url: str = "https://fapi.binance.com"
    market_proxy: str = ""
    market_timeout_seconds: float = Field(8.0, gt=0, le=30)
    market_max_weight_1m: int = Field(1200, ge=100, le=2400)
    market_snapshot_max_age_seconds: int = Field(60, ge=5, le=600)
    market_top_symbols: int = Field(8, ge=3, le=20)
    derivatives_depth_limit: int = Field(100, ge=20, le=1000)
    derivatives_thin_book_usdt: float = Field(250_000, gt=0)
    signal_min_net_rr: float = Field(2.0, ge=1, le=10)
    signal_validity_hours: float = Field(12.0, gt=0, le=72)
    risk_fee_pct: float = Field(0.05, ge=0, le=1)
    risk_slippage_pct: float = Field(0.03, ge=0, le=1)
    risk_cooldown_minutes: int = Field(30, ge=0, le=240)
    news_max_age_hours: int = Field(72, ge=1, le=168)
    news_event_window_minutes: int = Field(90, ge=10, le=1440)
    news_timeout_seconds: float = Field(10.0, gt=0, le=30)
    backtest_is_fraction: float = Field(0.7, ge=0.5, le=0.9)
    backtest_min_trades: int = Field(5, ge=3, le=100)
    backtest_min_candles: int = Field(200, ge=100, le=1000)
    paper_timeout_hours: int = Field(48, ge=1, le=720)
    scan_max_symbols: int = Field(10, ge=3, le=30)
    scan_min_quote_volume: float = Field(50_000_000, gt=0)
    scan_max_spread_pct: float = Field(0.1, gt=0, le=5)
    scan_min_seconds_between: int = Field(60, ge=10, le=3600)
    scan_auto_enabled: bool = True
    scan_interval_minutes: int = Field(15, ge=5, le=240)
    scan_top_results: int = Field(5, ge=1, le=20)
    alert_near_entry_atr: float = Field(0.5, gt=0, le=3)
    analyst_memory_turns: int = Field(12, ge=2, le=50)

    # Webhook mode: set the public https address (the Cloudflare Worker) and a secret.
    # Left empty the bot uses long polling instead.
    webhook_base_url: str = ""
    webhook_path: str = "/telegram/webhook"
    webhook_secret: str = ""

    # Phase 1 is analysis only. Turning execution on fails startup instead of silently arming a bot.
    trade_execution_enabled: bool = False

    @field_validator("bot_token")
    @classmethod
    def _check_token(cls, value: str) -> str:
        token = value.strip()
        if ":" not in token or len(token) < 20:
            raise ValueError("BOT_TOKEN does not look like a Telegram bot token")
        return token

    @field_validator("admin_ids")
    @classmethod
    def _check_admin_ids(cls, value: str) -> str:
        for part in value.split(","):
            if part.strip() and not part.strip().isdigit():
                raise ValueError("ADMIN_IDS must be comma separated numeric Telegram ids")
        return value

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value[len(prefix) :]
        return value

    @field_validator("webhook_base_url")
    @classmethod
    def _check_webhook_base_url(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        if url and not url.startswith("https://"):
            raise ValueError("WEBHOOK_BASE_URL must be the https address Telegram can reach")
        return url

    @field_validator("webhook_path")
    @classmethod
    def _check_webhook_path(cls, value: str) -> str:
        path = value.strip() or "/telegram/webhook"
        if not path.startswith("/"):
            raise ValueError("WEBHOOK_PATH must start with /")
        return path

    @field_validator("webhook_secret")
    @classmethod
    def _check_webhook_secret(cls, value: str) -> str:
        secret = value.strip()
        if secret and not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
            raise ValueError("WEBHOOK_SECRET must be 1-256 characters of A-Z, a-z, 0-9, _ or -")
        return secret

    @field_validator("telegram_proxy", "market_proxy")
    @classmethod
    def _check_proxy(cls, value: str) -> str:
        proxy = value.strip()
        if proxy and not re.match(r"^(https?|socks5h?)://", proxy):
            raise ValueError("a proxy must start with http://, https://, socks5:// or socks5h://")
        return proxy

    @field_validator("market_base_url")
    @classmethod
    def _check_market_base_url(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        if not url.startswith("https://"):
            raise ValueError("MARKET_BASE_URL must be an https address")
        return url

    @model_validator(mode="after")
    def _guardrails(self) -> "Settings":
        if self.trade_execution_enabled:
            raise ValueError("trade_execution_enabled is locked off in this version")
        if self.risk_per_trade_default > self.max_risk_per_trade:
            raise ValueError("RISK_PER_TRADE_DEFAULT cannot exceed MAX_RISK_PER_TRADE")
        if bool(self.webhook_base_url) != bool(self.webhook_secret):
            raise ValueError("WEBHOOK_BASE_URL and WEBHOOK_SECRET must be set together")
        return self

    @property
    def admin_id_set(self) -> frozenset[int]:
        return frozenset(int(part.strip()) for part in self.admin_ids.split(",") if part.strip())

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"production", "prod"}

    @property
    def webhook_enabled(self) -> bool:
        return bool(self.webhook_base_url)

    @property
    def webhook_url(self) -> str:
        return f"{self.webhook_base_url}{self.webhook_path}"

    @property
    def market_proxy_url(self) -> str:
        return self.market_proxy or self.telegram_proxy
