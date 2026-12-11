"""Application configuration: every value comes from the environment."""

from __future__ import annotations

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str
    admin_ids: str = ""
    database_url: str = "sqlite+aiosqlite:///./chef.db"
    environment: str = "development"
    log_level: str = "INFO"
    port: int = Field(8080, ge=1, le=65535)

    risk_per_trade_default: float = Field(0.5, gt=0, le=1.0)
    max_risk_per_trade: float = Field(1.0, gt=0, le=1.0)
    default_max_leverage: int = Field(5, ge=1, le=5)
    max_open_positions: int = Field(3, ge=1, le=10)
    daily_loss_limit_pct: float = Field(3.0, gt=0, le=10.0)

    rate_limit_per_minute: int = Field(20, ge=1, le=600)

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

    @model_validator(mode="after")
    def _guardrails(self) -> "Settings":
        if self.trade_execution_enabled:
            raise ValueError("trade_execution_enabled is locked off in phase 1")
        if self.risk_per_trade_default > self.max_risk_per_trade:
            raise ValueError("RISK_PER_TRADE_DEFAULT cannot exceed MAX_RISK_PER_TRADE")
        return self

    @property
    def admin_id_set(self) -> frozenset[int]:
        return frozenset(int(part.strip()) for part in self.admin_ids.split(",") if part.strip())

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"production", "prod"}
