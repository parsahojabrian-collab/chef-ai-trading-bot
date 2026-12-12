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
    (
        2,
        (
            """
            CREATE TABLE IF NOT EXISTS market_symbols (
                symbol TEXT PRIMARY KEY,
                base_asset TEXT,
                quote_asset TEXT,
                contract_type TEXT,
                status TEXT,
                price_precision INTEGER,
                quantity_precision INTEGER,
                min_notional DOUBLE PRECISION,
                tick_size DOUBLE PRECISION,
                step_size DOUBLE PRECISION,
                updated_at_ms BIGINT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS market_candles (
                symbol TEXT NOT NULL,
                interval TEXT NOT NULL,
                open_time_ms BIGINT NOT NULL,
                close_time_ms BIGINT NOT NULL,
                open DOUBLE PRECISION NOT NULL,
                high DOUBLE PRECISION NOT NULL,
                low DOUBLE PRECISION NOT NULL,
                close DOUBLE PRECISION NOT NULL,
                volume DOUBLE PRECISION NOT NULL,
                quote_volume DOUBLE PRECISION,
                trades INTEGER,
                closed BOOLEAN NOT NULL,
                fetched_at_ms BIGINT NOT NULL,
                PRIMARY KEY (symbol, interval, open_time_ms)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_market_candles_lookup ON market_candles (symbol, interval, open_time_ms)",
            """
            CREATE TABLE IF NOT EXISTS market_snapshots (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                mark_price DOUBLE PRECISION,
                index_price DOUBLE PRECISION,
                last_price DOUBLE PRECISION,
                price_change_pct_24h DOUBLE PRECISION,
                quote_volume_24h DOUBLE PRECISION,
                funding_rate DOUBLE PRECISION,
                next_funding_time_ms BIGINT,
                open_interest DOUBLE PRECISION,
                bid DOUBLE PRECISION,
                ask DOUBLE PRECISION,
                spread_pct DOUBLE PRECISION,
                fetched_at_ms BIGINT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_market_snapshots_symbol ON market_snapshots (symbol, fetched_at_ms)",
            """
            CREATE TABLE IF NOT EXISTS market_fetch_log (
                id TEXT PRIMARY KEY,
                endpoint TEXT NOT NULL,
                symbol TEXT,
                ok BOOLEAN NOT NULL,
                status INTEGER,
                weight_used INTEGER,
                latency_ms INTEGER,
                detail TEXT,
                created_at_ms BIGINT NOT NULL
            )
            """,
        ),
    ),
    (
        3,
        (
            """
            CREATE TABLE IF NOT EXISTS derivatives_snapshots (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                open_interest DOUBLE PRECISION,
                oi_change_1h DOUBLE PRECISION,
                oi_change_4h DOUBLE PRECISION,
                oi_change_24h DOUBLE PRECISION,
                funding_rate DOUBLE PRECISION,
                funding_time_ms BIGINT,
                taker_ratio DOUBLE PRECISION,
                taker_buy DOUBLE PRECISION,
                taker_sell DOUBLE PRECISION,
                cvd DOUBLE PRECISION,
                cvd_change DOUBLE PRECISION,
                bid_liquidity DOUBLE PRECISION,
                ask_liquidity DOUBLE PRECISION,
                book_imbalance DOUBLE PRECISION,
                spread_pct DOUBLE PRECISION,
                fetched_at_ms BIGINT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS open_interest_points (
                symbol TEXT NOT NULL,
                period TEXT NOT NULL,
                time_ms BIGINT NOT NULL,
                value DOUBLE PRECISION NOT NULL,
                value_usdt DOUBLE PRECISION,
                fetched_at_ms BIGINT NOT NULL,
                PRIMARY KEY (symbol, period, time_ms)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_open_interest_points ON open_interest_points (symbol, period, time_ms)",
        ),
    ),
    (
        4,
        (
            """
            CREATE TABLE IF NOT EXISTS signals (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                direction TEXT NOT NULL,
                status TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                entry_low DOUBLE PRECISION NOT NULL,
                entry_high DOUBLE PRECISION NOT NULL,
                entry_ref DOUBLE PRECISION NOT NULL,
                stop_loss DOUBLE PRECISION NOT NULL,
                tp1 DOUBLE PRECISION NOT NULL,
                tp2 DOUBLE PRECISION NOT NULL,
                gross_rr DOUBLE PRECISION NOT NULL,
                net_rr DOUBLE PRECISION NOT NULL,
                risk_pct DOUBLE PRECISION NOT NULL,
                structure_note TEXT,
                liquidity_note TEXT,
                derivatives_note TEXT,
                opposing_note TEXT,
                invalidation_note TEXT,
                created_at_ms BIGINT NOT NULL,
                updated_at_ms BIGINT NOT NULL,
                expires_at_ms BIGINT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_signals_symbol ON signals (symbol, created_at_ms)",
            """
            CREATE TABLE IF NOT EXISTS signal_updates (
                id TEXT PRIMARY KEY,
                signal_id TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT,
                price DOUBLE PRECISION,
                at_ms BIGINT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_signal_updates_signal ON signal_updates (signal_id, at_ms)",
        ),
    ),
    (
        5,
        (
            """
            CREATE TABLE IF NOT EXISTS risk_positions (
                id TEXT PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                signal_id TEXT,
                symbol TEXT NOT NULL,
                group_name TEXT NOT NULL,
                direction TEXT NOT NULL,
                entry DOUBLE PRECISION NOT NULL,
                stop DOUBLE PRECISION NOT NULL,
                tp1 DOUBLE PRECISION,
                quantity DOUBLE PRECISION NOT NULL,
                notional DOUBLE PRECISION NOT NULL,
                margin DOUBLE PRECISION NOT NULL,
                leverage INTEGER NOT NULL,
                risk_amount DOUBLE PRECISION NOT NULL,
                status TEXT NOT NULL,
                pnl_usd DOUBLE PRECISION,
                opened_at_ms BIGINT NOT NULL,
                closed_at_ms BIGINT
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_risk_positions_user ON risk_positions (telegram_id, status, opened_at_ms)",
        ),
    ),
    (
        6,
        (
            """
            CREATE TABLE IF NOT EXISTS news_items (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                link TEXT NOT NULL,
                published_at_ms BIGINT NOT NULL,
                event_at_ms BIGINT,
                reliability TEXT NOT NULL,
                affected TEXT,
                effect TEXT,
                relevance DOUBLE PRECISION,
                fetched_at_ms BIGINT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_news_items_time ON news_items (published_at_ms)",
        ),
    ),
    (
        7,
        (
            """
            CREATE TABLE IF NOT EXISTS backtest_runs (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                interval TEXT NOT NULL,
                strategy_version TEXT NOT NULL,
                params TEXT,
                in_sample TEXT,
                out_sample TEXT,
                notes TEXT,
                status TEXT NOT NULL,
                created_at_ms BIGINT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS backtest_trades (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                direction TEXT NOT NULL,
                entry_ms BIGINT NOT NULL,
                exit_ms BIGINT NOT NULL,
                entry DOUBLE PRECISION NOT NULL,
                stop DOUBLE PRECISION NOT NULL,
                target DOUBLE PRECISION NOT NULL,
                exit_price DOUBLE PRECISION NOT NULL,
                outcome TEXT NOT NULL,
                gross_r DOUBLE PRECISION NOT NULL,
                net_r DOUBLE PRECISION NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_backtest_trades_run ON backtest_trades (run_id, entry_ms)",
        ),
    ),
    (
        8,
        (
            """
            CREATE TABLE IF NOT EXISTS scan_runs (
                id TEXT PRIMARY KEY,
                started_at_ms BIGINT NOT NULL,
                finished_at_ms BIGINT NOT NULL,
                scanned INTEGER NOT NULL,
                active INTEGER NOT NULL,
                waiting INTEGER NOT NULL,
                rejected INTEGER NOT NULL,
                note TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS scan_opportunities (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                direction TEXT,
                status TEXT NOT NULL,
                net_rr DOUBLE PRECISION,
                distance_atr DOUBLE PRECISION,
                confirmations INTEGER NOT NULL,
                score DOUBLE PRECISION NOT NULL,
                reason TEXT,
                created_at_ms BIGINT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_scan_opportunities_run ON scan_opportunities (run_id, score)",
            """
            CREATE TABLE IF NOT EXISTS watchlist (
                telegram_id BIGINT NOT NULL,
                symbol TEXT NOT NULL,
                created_at_ms BIGINT NOT NULL,
                PRIMARY KEY (telegram_id, symbol)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS scanner_alerts (
                id TEXT PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                symbol TEXT NOT NULL,
                signal_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                detail TEXT,
                created_at_ms BIGINT NOT NULL,
                UNIQUE (telegram_id, symbol, signal_id, kind)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_scanner_alerts_user ON scanner_alerts (telegram_id, created_at_ms)",
        ),
    ),
    (
        9,
        (
            """
            CREATE TABLE IF NOT EXISTS analyst_messages (
                id TEXT PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                role TEXT NOT NULL,
                text TEXT NOT NULL,
                intent TEXT,
                symbol TEXT,
                created_at_ms BIGINT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_analyst_messages_user ON analyst_messages (telegram_id, created_at_ms)",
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
