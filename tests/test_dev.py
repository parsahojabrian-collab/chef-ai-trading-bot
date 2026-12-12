from __future__ import annotations

from types import SimpleNamespace

import pytest

from chef.bot.handlers import dev
from chef.bot.state import AppState, default_setting_values
from chef.constants import STATE_KEY
from chef.db.engine import create_session_factory
from chef.security import RateLimiter
from chef.services.runtime import Runtime
from tests.conftest import ADMIN_ID


class FakeUser:
    def __init__(self, telegram_id: int) -> None:
        self.id = telegram_id
        self.username = f"user{telegram_id}"
        self.first_name = "Tester"


class FakeMessage:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def reply_text(self, text: str, **kwargs) -> None:
        self.sent.append(text)


def make_update(telegram_id: int):
    message = FakeMessage()
    return SimpleNamespace(effective_user=FakeUser(telegram_id), effective_message=message), message


def make_context(state: AppState, args: list[str] | None = None):
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={STATE_KEY: state}), args=args or [], user_data={}
    )


@pytest.fixture
def state(settings, engine) -> AppState:
    return AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(100),
        setting_defaults=default_setting_values(settings),
    )


def test_only_fixed_commands_exist():
    assert dev.TESTS == ("-m", "pytest", "-q")
    assert dev.GIT_LOG[0] == "git"
    assert dev.GIT_STATUS[0] == "git"


def test_output_is_shortened_from_the_top():
    text = "a" * 100 + "\n" + "b" * 100
    shortened = dev._shorten(text, limit=50)
    assert len(shortened) <= 60
    assert shortened.startswith("…")


def test_a_short_output_is_untouched():
    assert dev._shorten("ok", limit=50) == "ok"


async def test_usage_is_explained(state):
    update, message = make_update(ADMIN_ID)
    await dev.dev_command(update, make_context(state))
    assert "/dev tests" in message.sent[0]


async def test_a_normal_user_is_refused(state):
    update, message = make_update(42)
    await dev.dev_command(update, make_context(state, args=["tests"]))
    assert "ادمین" in message.sent[0]
