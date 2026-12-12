"""The shared look: one frame, escaped HTML, and a button for every screen."""

from __future__ import annotations

from types import SimpleNamespace

from telegram.error import BadRequest

from chef.bot import texts, ui
from chef.bot.handlers import analyst, nav


class FakeMessage:
    def __init__(self, error: str | None = None) -> None:
        self.edited: list[str] = []
        self.sent: list[str] = []
        self._error = error

    async def edit_text(self, text: str, **kwargs) -> None:
        if self._error:
            raise BadRequest(self._error)
        self.edited.append(text)

    async def reply_text(self, text: str, **kwargs) -> None:
        self.sent.append(text)


class FakeQuery:
    def __init__(self, data: str | None, message: FakeMessage | None = None) -> None:
        self.data = data
        self.message = message if message is not None else FakeMessage()
        self.from_user = SimpleNamespace(id=42)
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


def test_a_heading_colon_does_not_leak_into_the_title():
    assert ui.card("سیگنال‌های اخیر:\nبدنه").startswith("<b>سیگنال‌های اخیر</b>\n")


def test_every_button_has_its_own_screen_and_route():
    keyboard = ui.menu()
    data = [button.callback_data for row in keyboard.inline_keyboard for button in row]
    assert data[0] == "nav:MARKET"
    assert len(data) == len(set(data))
    assert {item.partition(":")[2] for item in data} <= set(nav.ROUTES)

    asks = [button.callback_data for row in ui.analyst_menu().inline_keyboard for button in row]
    assert {item.partition(":")[2] for item in asks if item.startswith("ask:")} == set(
        texts.ANALYST_QUESTIONS
    )


async def test_a_quick_question_button_passes_its_key(monkeypatch):
    args: list[list[str]] = []

    async def fake(update, context):
        args.append(context.args)

    monkeypatch.setattr(analyst, "prompt_command", fake)
    query = FakeQuery("ask:BTC")

    await nav.answer(SimpleNamespace(callback_query=query), SimpleNamespace(args=None))

    assert args == [["BTC"]]
    assert query.answered


def test_a_text_leaves_the_module_as_one_card():
    assert texts.scan_busy().startswith("<b>")
    assert texts.scan_busy().endswith("</b>")


async def test_a_button_opens_the_screen_it_sits_under(monkeypatch):
    screens: list[object] = []

    async def fake(update, context):
        screens.append(update.effective_message)
        await update.effective_message.reply_text("<b>صفحه</b>")

    monkeypatch.setitem(nav.ROUTES, "HELP", fake)
    query = FakeQuery("nav:HELP")
    context = SimpleNamespace(args=None)

    await nav.navigate(SimpleNamespace(callback_query=query), context)

    assert query.answered
    assert isinstance(screens[0], ui.Screen)
    assert query.message.edited == ["<b>صفحه</b>"]
    assert query.message.sent == []
    assert context.args == []


async def test_an_old_screen_is_sent_again_when_it_cannot_be_edited(monkeypatch):
    async def fake(update, context):
        await update.effective_message.reply_text("<b>صفحه</b>")

    monkeypatch.setitem(nav.ROUTES, "HELP", fake)
    query = FakeQuery("nav:HELP", FakeMessage(error="message can't be edited"))

    await nav.navigate(SimpleNamespace(callback_query=query), SimpleNamespace(args=None))

    assert query.message.sent == ["<b>صفحه</b>"]


async def test_the_same_screen_again_does_not_post_another_message(monkeypatch):
    async def fake(update, context):
        await update.effective_message.reply_text("<b>صفحه</b>")

    monkeypatch.setitem(nav.ROUTES, "HELP", fake)
    query = FakeQuery("nav:HELP", FakeMessage(error="Message is not modified"))

    await nav.navigate(SimpleNamespace(callback_query=query), SimpleNamespace(args=None))

    assert query.message.sent == []


async def test_a_second_part_of_one_screen_is_a_new_message():
    message = FakeMessage()
    screen = ui.Screen(message)

    await screen.reply_text("پارت یک")
    await screen.reply_text("پارت دو")

    assert message.edited == ["پارت یک"]
    assert message.sent == ["پارت دو"]


async def test_an_unknown_button_answers_and_changes_nothing():
    query = FakeQuery("nav:NOT_A_SCREEN")
    context = SimpleNamespace(args=None)

    await nav.navigate(SimpleNamespace(callback_query=query), context)

    assert query.answered
    assert query.message.edited == []
    assert context.args is None


async def test_a_click_without_its_message_is_ignored():
    query = FakeQuery("nav:HELP")
    query.message = None
    context = SimpleNamespace(args=None)

    await nav.navigate(SimpleNamespace(callback_query=query), context)

    assert query.answered
    assert context.args is None
