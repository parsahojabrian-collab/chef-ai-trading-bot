"""/ask, /report and free text: the analyst answers from real data.

A message that is not a command belongs to the analyst. When the analyst is not
configured the user is told which commands exist, never given a made-up answer.
"""

from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from chef.bot import texts, ui
from chef.bot.state import get_state
from chef.bot.users import current_user_id

logger = logging.getLogger(__name__)

MAX_MESSAGE = 4000


async def home_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The analyst screen: what it can be asked, and one tap to ask it."""
    await update.effective_message.reply_text(
        texts.analyst_home(), reply_markup=ui.analyst_menu()
    )


async def prompt_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A quick question behind a button; the key names one in `texts.ANALYST_QUESTIONS`."""
    key = (context.args[0] if context.args else "").strip().upper()
    question = texts.ANALYST_QUESTIONS.get(key)
    if question is None:
        await update.effective_message.reply_text(texts.analyst_usage())
        return
    await _answer(update, context, question)


async def ask_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    question = " ".join(arg for arg in context.args).strip()
    if not question:
        await update.effective_message.reply_text(texts.analyst_usage())
        return
    await _answer(update, context, question)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    message = update.effective_message
    if message is None:
        return
    question = (message.text or "").strip()
    if not question:
        return
    if state.analyst is None:
        await message.reply_text(texts.UNKNOWN_COMMAND)
        return
    await _answer(update, context, question)


async def report_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = get_state(context.application)
    if state.analyst is None:
        await update.effective_message.reply_text(texts.analyst_usage())
        return
    window = context.args[0].strip().lower() if context.args else "daily"
    if window not in {"daily", "weekly"}:
        await update.effective_message.reply_text(texts.report_usage())
        return

    answer = await state.analyst.report(window, telegram_id=update.effective_user.id)
    await _send(update, texts.analyst_text(answer, state.settings))


async def _answer(update: Update, context: ContextTypes.DEFAULT_TYPE, question: str) -> None:
    state = get_state(context.application)
    if state.analyst is None:
        await update.effective_message.reply_text(texts.UNKNOWN_COMMAND)
        return
    user_id = await current_user_id(state, update, context)
    answer = await state.analyst.answer(
        question, telegram_id=update.effective_user.id, user_id=user_id
    )
    await _send(update, texts.analyst_text(answer, state.settings))


async def _send(update: Update, text: str) -> None:
    """Telegram refuses a message over 4000 characters, so a long answer is split."""
    parts = _chunks(text)
    for index, chunk in enumerate(parts):
        # The shortcuts sit under the last part, once, not under every part.
        markup = ui.analyst_menu() if index == len(parts) - 1 else None
        await update.effective_message.reply_text(chunk, reply_markup=markup)


def _chunks(text: str, limit: int = MAX_MESSAGE) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for line in text.splitlines():
        if len(current) + len(line) + 1 > limit:
            if current:
                parts.append(current)
            current = line[:limit]
            continue
        current = f"{current}\n{line}" if current else line
    if current:
        parts.append(current)
    return parts


def register(application: Application) -> None:
    application.add_handler(CommandHandler("analyst", home_command))
    application.add_handler(CommandHandler("ask", ask_command))
    application.add_handler(CommandHandler("report", report_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
