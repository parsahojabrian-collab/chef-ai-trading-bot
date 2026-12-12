"""The shared look: one frame, escaped HTML, and a button for every screen."""

from __future__ import annotations

from types import SimpleNamespace

from chef.bot import texts, ui
from chef.bot.handlers import nav


class FakeQuery:
    def __init__(self, data: str | None) -> None:
        self.data = data
        self.answered = False

    async def answer(self) -> None:
        self.answered = True


def test_a_card_puts_the_title_on_top_and_the_rest_under_a_rule():
    text = ui.card("وضعیت CHEF AI\nنسخه: 1\n\nموتورها:\n- داده بازار")
    lines = text.splitlines()
    assert lines[0] == "<b>وضعیت CHEF AI</b>"
    assert lines[1] == ui.RULE
    assert "<b>موتورها:</b>" in text
    assert "• داده بازار" in text


def test_a_one_line_reply_stays_one_bold_line():
    assert ui.card("BTCUSDT حذف شد.") == "<b>BTCUSDT حذف شد.</b>"


def test_html_is_escaped_so_a_symbol_cannot_break_a_message():
    text = ui.card("وضعیت\nنماد: A<B>&C")
    assert "A&lt;B&gt;&amp;C" in text
    assert "<B>" not in text


def test_a_screen_built_from_another_screen_keeps_one_frame():
    inner = ui.card("عنوان\nبدنه")
    assert ui.card(inner) == inner
    assert inner.count(ui.RULE) == 1


def test_every_button_has_its_own_screen_and_route():
    keyboard = ui.menu()
    data = [button.callback_data for row in keyboard.inline_keyboard for button in row]
    assert data[0] == "nav:MARKET"
    assert len(data) == len(set(data))
    assert {item.partition(":")[2] for item in data} == set(nav.ROUTES)


def test_a_text_leaves_the_module_as_one_card():
    assert texts.scan_busy().startswith("<b>")
    assert texts.scan_busy().endswith("</b>")


async def test_a_button_runs_the_handler_its_command_runs(monkeypatch):
    calls: list[str] = []

    async def fake(update, context):
        calls.append(update.callback_query.data)

    monkeypatch.setitem(nav.ROUTES, "HELP", fake)
    query = FakeQuery("nav:HELP")
    context = SimpleNamespace(args=None, application=SimpleNamespace(bot_data={}))

    await nav.navigate(SimpleNamespace(callback_query=query), context)

    assert query.answered
    assert calls == ["nav:HELP"]
    assert context.args == []


async def test_an_unknown_button_answers_and_does_nothing():
    query = FakeQuery("nav:NOT_A_SCREEN")
    context = SimpleNamespace(args=None, application=SimpleNamespace(bot_data={}))

    await nav.navigate(SimpleNamespace(callback_query=query), context)

    assert query.answered
    assert context.args is None
