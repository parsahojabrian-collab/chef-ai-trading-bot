"""The look of every message: one bold title, one rule, then the body.

Handlers never build this. `chef.bot.texts` returns plain Persian text and `card`
turns it into the HTML Telegram renders, so every screen shares one frame, one set
of bullets and one navigation row.
"""

from __future__ import annotations

from html import escape
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.error import BadRequest

RULE = "─" * 16
MAX_HEADING = 60

# The same screens the commands open, in the order an operator reads them.
MENU: tuple[tuple[tuple[str, str], ...], ...] = (
    (("MARKET", "بازار"), ("SCAN", "اسکن"), ("SIGNALS", "سیگنال‌ها")),
    (("POSITION", "حجم"), ("NEWS", "اخبار"), ("ANALYST", "تحلیل‌گر")),
    (("STATUS", "وضعیت"), ("WATCH", "واچ‌لیست"), ("SETTINGS", "تنظیمات")),
    (("HELP", "راهنما"),),
)

# The questions the analyst screen asks with one tap; the keys live in `texts`.
ASKS: tuple[tuple[tuple[str, str], ...], ...] = (
    (("SIGNAL", "سیگنال داریم؟"), ("BTC", "تحلیل بیت‌کوین")),
    (("REPORT", "گزارش هفتگی"), ("PERF", "عملکرد من")),
)


def esc(value: object) -> str:
    return escape(str(value), quote=False)


def _is_heading(line: str) -> bool:
    return line.endswith(":") and len(line) <= MAX_HEADING


def body(text: str) -> str:
    """The lines of one screen: escaped, headings bold, bullets as a dot."""
    lines: list[str] = []
    for raw in str(text).strip().splitlines():
        line = raw.rstrip()
        if line.startswith("- "):
            lines.append(f"• {esc(line[2:])}")
        elif _is_heading(line):
            lines.append(f"<b>{esc(line)}</b>")
        else:
            lines.append(esc(line))
    return "\n".join(lines)


def card(text: str, *, title: str | None = None) -> str:
    """The first line becomes the title; a one-line reply stays one bold line."""
    content = str(text).strip()
    if not content:
        return ""
    lines = content.splitlines()
    if len(lines) > 1 and lines[1] == RULE:
        return content  # already framed, so a screen built from another screen keeps one frame
    if title is None:
        head, _, rest = content.partition("\n")
    else:
        head, rest = title, content
    # «سیگنال‌های اخیر:» reads as a heading, so the colon stays in the body's style only.
    head = head[:-1] if head.endswith(":") else head
    if not rest.strip():
        return f"<b>{esc(head)}</b>"
    return f"<b>{esc(head)}</b>\n{RULE}\n{body(rest)}"


def menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(label, callback_data=f"nav:{key}") for key, label in row]
            for row in MENU
        ]
    )


def analyst_menu() -> InlineKeyboardMarkup:
    """One tap per question, and a way back to the main menu."""
    rows = [
        [InlineKeyboardButton(label, callback_data=f"ask:{key}") for key, label in row]
        for row in ASKS
    ]
    rows.append([InlineKeyboardButton("منوی اصلی", callback_data="nav:HOME")])
    return InlineKeyboardMarkup(rows)



class Screen:
    """A button replaces the message it sits under instead of stacking another one."""

    def __init__(self, message: Message) -> None:
        self._message = message
        self._drawn = False

    async def reply_text(self, text: str, **kwargs: Any) -> None:
        if self._drawn:
            # A long answer is sent in parts: only the first one replaces the screen.
            await self._message.reply_text(text, **kwargs)
            return
        self._drawn = True
        try:
            await self._message.edit_text(text, **kwargs)
        except BadRequest as exc:
            if "not modified" in str(exc).lower():
                return
            # A message too old to edit is sent again, so the screen still opens.
            await self._message.reply_text(text, **kwargs)
