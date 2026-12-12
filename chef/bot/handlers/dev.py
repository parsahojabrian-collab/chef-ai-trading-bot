"""Admin-only /dev: run the project's own tests or show the deployed git state.

Only fixed commands, never user text, and never a shell: this exists so the same
test suite and the same checkout that runs the bot can be checked from the chat.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from chef.bot.handlers.admin import admin_only

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
TIMEOUT_SECONDS = 240
MAX_CHARS = 3500

TESTS = ("-m", "pytest", "-q")
GIT_LOG = ("git", "log", "-1", "--oneline")
GIT_STATUS = ("git", "status", "--short")


def _shorten(text: str, limit: int = MAX_CHARS) -> str:
    if len(text) <= limit:
        return text
    return "…\n" + text[-limit:]


async def _run(*command: str) -> str:
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=str(REPO_ROOT),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        return f"دستور در {TIMEOUT_SECONDS} ثانیه تمام نشد و متوقف شد."
    return _shorten(stdout.decode("utf-8", errors="replace").strip() or "(بدون خروجی)")


@admin_only
async def dev_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    action = context.args[0].strip().lower() if context.args else ""

    if action in {"tests", "test"}:
        import sys

        output = await _run(sys.executable, *TESTS)
        header = "تست‌های پروژه روی همین نسخه اجرا شد:"
    elif action == "git":
        log = await _run(*GIT_LOG)
        status = await _run(*GIT_STATUS)
        output = f"{log}\n\n{status}"
        header = "وضعیت همین نسخه:"
    else:
        await update.effective_message.reply_text(
            "استفاده: /dev tests (اجرای تست‌ها) یا /dev git (نسخه و تغییرات)"
        )
        return

    logger.info("/dev %s by %s", action, update.effective_user.id)
    # Raw tool output, so it is sent as plain text: HTML would reject a log with < or &.
    await update.effective_message.reply_text(f"{header}\n\n{output}", parse_mode=None)


def register(application: Application) -> None:
    application.add_handler(CommandHandler("dev", dev_command))
