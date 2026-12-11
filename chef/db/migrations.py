"""Versioned schema migrations.

Each entry is one immutable version. Applied versions are recorded in ``schema_migrations``,
so a new migration is appended here and never edited after it shipped.
Every statement must be a single statement: SQLAlchemy cannot batch them for asyncpg.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

_SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        1,
        (
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                telegram_id BIGINT NOT NULL UNIQUE,
                username TEXT,
                first_name TEXT,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_seen_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                risk_per_trade_pct DOUBLE PRECISION NOT NULL DEFAULT 0.5,
                max_leverage INTEGER NOT NULL DEFAULT 5,
                account_balance DOUBLE PRECISION,
                max_open_positions INTEGER NOT NULL DEFAULT 3,
                daily_loss_limit_pct DOUBLE PRECISION NOT NULL DEFAULT 3.0,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS system_flags (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id TEXT PRIMARY KEY,
                telegram_id BIGINT,
                kind TEXT NOT NULL,
                detail TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_audit_events_created_at ON audit_events (created_at)",
        ),
    ),
)


async def run_migrations(engine: AsyncEngine) -> int:
    """Apply every missing version and return the resulting schema version."""
    async with engine.begin() as connection:
        await connection.execute(text(_SCHEMA_MIGRATIONS_DDL))
        applied = {row[0] for row in await connection.execute(text("SELECT version FROM schema_migrations"))}
        for version, statements in MIGRATIONS:
            if version in applied:
                continue
            for statement in statements:
                await connection.execute(text(statement))
            await connection.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:version)"), {"version": version}
            )
    return MIGRATIONS[-1][0]
