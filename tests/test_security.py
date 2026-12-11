from __future__ import annotations

from chef.security import REDACTED, RateLimiter, is_admin, redact


def test_redact_removes_known_secrets():
    token = "123456:ABCDEFGHIJKLMNOP"
    message = f"calling api.telegram.org/bot{token}/getMe failed"
    cleaned = redact(message, [token, ""])
    assert token not in cleaned
    assert REDACTED in cleaned


def test_redact_ignores_short_values():
    assert redact("value is 12", ["12"]) == "value is 12"


def test_is_admin():
    assert is_admin(7, frozenset({7, 8}))
    assert not is_admin(9, frozenset({7, 8}))


def test_rate_limiter_blocks_after_limit():
    limiter = RateLimiter(limit=3, window_seconds=60)
    assert all(limiter.allow(1, now=0) for _ in range(3))
    assert limiter.allow(1, now=0) is False
    assert limiter.allow(1, now=61) is True


def test_rate_limiter_is_per_key():
    limiter = RateLimiter(limit=1)
    assert limiter.allow("a", now=0)
    assert limiter.allow("b", now=0)
