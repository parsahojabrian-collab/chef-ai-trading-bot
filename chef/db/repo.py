"""All phase-1 SQL lives here."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

SETTING_FIELDS: tuple[str, ...] = (
    "risk_per_trade_pct",
    "max_leverage",
    "account_balance",
    "max_open_positions",
    "daily_loss_limit_pct",
)

_USER_COLUMNS = "id, telegram_id, username, first_name, role"


async def ensure_user(
    session: AsyncSession,
    telegram_id: int,
    *,
    username: str | None = None,
    first_name: str | None = None,
    role: str = "user",
    defaults: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Create the user on first contact, then keep profile and role in sync."""
    row = (
        await session.execute(
            text(f"SELECT {_USER_COLUMNS} FROM users WHERE telegram_id = :telegram_id"),
            {"telegram_id": telegram_id},
        )
    ).mappings().first()

    if row is None:
        user_id = uuid.uuid4().hex
        await session.execute(
            text(
                "INSERT INTO users (id, telegram_id, username, first_name, role) "
                "VALUES (:id, :telegram_id, :username, :first_name, :role)"
            ),
            {"id": user_id, "telegram_id": telegram_id, "username": username, "first_name": first_name, "role": role},
        )
        await _insert_settings(session, user_id, defaults or {})
    else:
        user_id = row["id"]
        await session.execute(
            text(
                "UPDATE users SET username = :username, first_name = :first_name, role = :role, "
                "last_seen_at = CURRENT_TIMESTAMP WHERE id = :id"
            ),
            {"username": username, "first_name": first_name, "role": role, "id": user_id},
        )

    return {
        "id": user_id,
        "telegram_id": telegram_id,
        "username": username,
        "first_name": first_name,
        "role": role,
    }


async def _insert_settings(session: AsyncSession, user_id: str, defaults: Mapping[str, Any]) -> None:
    values = {field: defaults[field] for field in SETTING_FIELDS if field in defaults}
    columns = ", ".join(("user_id", *values))
    placeholders = ", ".join(f":{column}" for column in ("user_id", *values))
    await session.execute(
        text(f"INSERT INTO user_settings ({columns}) VALUES ({placeholders})"),
        {"user_id": user_id, **values},
    )


async def get_settings(session: AsyncSession, user_id: str) -> dict[str, Any]:
    row = (
        await session.execute(
            text(f"SELECT user_id, {', '.join(SETTING_FIELDS)} FROM user_settings WHERE user_id = :user_id"),
            {"user_id": user_id},
        )
    ).mappings().first()
    return dict(row) if row else {}


async def update_settings(session: AsyncSession, user_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {key: value for key, value in changes.items() if key in SETTING_FIELDS}
    if allowed:
        assignments = ", ".join(f"{key} = :{key}" for key in allowed)
        await session.execute(
            text(f"UPDATE user_settings SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE user_id = :user_id"),
            {**allowed, "user_id": user_id},
        )
    return await get_settings(session, user_id)


async def count_users(session: AsyncSession) -> int:
    return int((await session.execute(text("SELECT COUNT(*) FROM users"))).scalar_one())


async def get_flag(session: AsyncSession, key: str, default: bool = False) -> bool:
    value = (
        await session.execute(text("SELECT value FROM system_flags WHERE key = :key"), {"key": key})
    ).scalar_one_or_none()
    return default if value is None else value == "true"


async def set_flag(session: AsyncSession, key: str, value: bool) -> None:
    await session.execute(
        text(
            "INSERT INTO system_flags (key, value, updated_at) VALUES (:key, :value, CURRENT_TIMESTAMP) "
            "ON CONFLICT (key) DO UPDATE SET value = :value, updated_at = CURRENT_TIMESTAMP"
        ),
        {"key": key, "value": "true" if value else "false"},
    )


async def log_event(
    session: AsyncSession,
    kind: str,
    *,
    telegram_id: int | None = None,
    detail: Mapping[str, Any] | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO audit_events (id, telegram_id, kind, detail) "
            "VALUES (:id, :telegram_id, :kind, :detail)"
        ),
        {
            "id": uuid.uuid4().hex,
            "telegram_id": telegram_id,
            "kind": kind,
            "detail": json.dumps(detail, ensure_ascii=False) if detail is not None else None,
        },
    )


async def recent_events(session: AsyncSession, limit: int = 5) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                "SELECT kind, telegram_id, created_at FROM audit_events "
                "ORDER BY created_at DESC LIMIT :limit"
            ),
            {"limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def schema_version(session: AsyncSession) -> int:
    return int((await session.execute(text("SELECT COALESCE(MAX(version), 0) FROM schema_migrations"))).scalar_one())


async def ping(session: AsyncSession) -> bool:
    try:
        await session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
