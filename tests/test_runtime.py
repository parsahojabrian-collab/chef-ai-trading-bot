from __future__ import annotations

from chef.services.runtime import Runtime, format_uptime


def test_uptime_is_written_in_persian_words():
    assert format_uptime(0) == "0 دقیقه"
    assert format_uptime(190) == "3 دقیقه"
    assert format_uptime(3_900) == "1 ساعت و 5 دقیقه"
    assert format_uptime(90_000) == "1 روز و 1 ساعت"


def test_a_new_runtime_has_not_touched_the_database_yet():
    runtime = Runtime(version="test")

    assert runtime.db_ok is False
    assert runtime.last_error is None
    assert runtime.uptime_seconds() >= 0
