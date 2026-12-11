"""Secret redaction, admin checks and per-user rate limiting."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Iterable

REDACTED = "***"


def redact(text: str, secrets: Iterable[str]) -> str:
    """Replace every occurrence of a known secret value with a placeholder."""
    cleaned = text
    for secret in secrets:
        if secret and len(secret) >= 8:
            cleaned = cleaned.replace(secret, REDACTED)
    return cleaned


def is_admin(user_id: int, admin_ids: frozenset[int]) -> bool:
    return user_id in admin_ids


class RateLimiter:
    """Sliding-window limiter. In-memory is enough for one bot process."""

    def __init__(self, limit: int, window_seconds: float = 60.0) -> None:
        self._limit = limit
        self._window = window_seconds
        self._hits: dict[object, deque[float]] = {}

    def allow(self, key: object, now: float | None = None) -> bool:
        moment = time.monotonic() if now is None else now
        hits = self._hits.setdefault(key, deque())
        while hits and moment - hits[0] > self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            return False
        hits.append(moment)
        # shortcut: keys are only pruned lazily, so drop the empty ones once the map gets big
        if len(self._hits) > 5000:
            self._hits = {k: v for k, v in self._hits.items() if v}
        return True
