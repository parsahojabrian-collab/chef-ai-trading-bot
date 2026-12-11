"""Commands whose engine does not exist yet.

They answer with the phase that will implement them. No placeholder data, no fake analysis:
the bot says what it cannot do rather than inventing a price or a signal.
"""

from __future__ import annotations

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from chef.bot import texts

UNAVAILABLE: dict[str, tuple[int, str]] = {
    "market": (2, "موتور داده بازار هنوز به Binance USD-M Futures وصل نشده است."),
    "btc": (3, "تحلیل تکنیکال و ساختار بازار در فاز ۳ ساخته می‌شود."),
    "eth": (3, "تحلیل تکنیکال و ساختار بازار در فاز ۳ ساخته می‌شود."),
    "signals": (5, "موتور تولید و ارزیابی ستاپ در فاز ۵ ساخته می‌شود."),
    "history": (5, "تاریخچه سیگنال‌ها از فاز ۵ ثبت می‌شود."),
    "position": (6, "محاسبه حجم معامله بر اساس ریسک در فاز ۶ ساخته می‌شود."),
    "news": (7, "موتور اخبار و رویدادها در فاز ۷ ساخته می‌شود."),
    "performance": (8, "ارزیابی عملکرد به بک‌تست و ثبت نتایج فاز ۸ نیاز دارد."),
    "scan": (9, "اسکن خودکار بازار و رتبه‌بندی فرصت‌ها در فاز ۹ ساخته می‌شود."),
    "watchlist": (9, "واچ‌لیست همراه با اسکن خودکار در فاز ۹ فعال می‌شود."),
    "analyze": (10, "تحلیل‌گر هوشمند در فاز ۱۰ فعال می‌شود."),
}


def make_handler(command: str):
    phase, reason = UNAVAILABLE[command]

    async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(texts.unavailable(command, phase, reason))

    return handler


async def unknown_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(texts.UNKNOWN_COMMAND)


def register(application: Application) -> None:
    for command in UNAVAILABLE:
        application.add_handler(CommandHandler(command, make_handler(command)))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, unknown_text))
