"""Every user-facing string. Handlers compose nothing themselves."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from chef.config import Settings
from chef.services.runtime import format_uptime

RISK_LOCK_NOTE = (
    "CHEF موجودی یا ریسک شما را حدس نمی‌زند؛ هر عددی که ثبت کنید فقط برای محاسبه حجم معامله استفاده می‌شود."
)

NOT_ADMIN = "این دستور فقط برای ادمین است."
RATE_LIMITED = "تعداد درخواست‌ها زیاد است. یک دقیقه صبر کن و دوباره تلاش کن."
MAINTENANCE_USER = "سیستم موقتاً در حالت تعمیر است. لطفاً بعداً تلاش کن."
GENERIC_ERROR = "خطایی در پردازش درخواست رخ داد. جزئیات در لاگ سرور ثبت شد؛ دوباره تلاش کن."
UNKNOWN_COMMAND = "این دستور را نمی‌شناسم. فهرست دستورها: /help"

ENGINES = (
    "داده بازار: فاز ۲ — متصل نیست",
    "تحلیل تکنیکال و ساختار: فاز ۳ — ساخته نشده",
    "مشتقات و نقدینگی: فاز ۴ — ساخته نشده",
    "موتور سیگنال: فاز ۵ — ساخته نشده",
    "موتور ریسک و حجم: فاز ۶ — ساخته نشده",
    "اخبار و رویدادها: فاز ۷ — ساخته نشده",
    "بک‌تست و پیپر تریدینگ: فاز ۸ — ساخته نشده",
    "اسکن خودکار بازار: فاز ۹ — ساخته نشده",
    "تحلیل‌گر هوشمند: فاز ۱۰ — ساخته نشده",
)


def welcome(name: str | None = None) -> str:
    who = f" {name}" if name else ""
    return (
        f"سلام{who}.\n"
        "من CHEF AI هستم؛ دستیار تحلیل بازار ارزهای دیجیتال.\n\n"
        "نسخه فعلی فاز ۱ است: زیرساخت ربات، مدیریت کاربر، تنظیمات و قواعد ریسک فعال شده‌اند. "
        "موتورهای داده بازار از فاز ۲ اضافه می‌شوند، پس تا آن زمان هیچ قیمت، سیگنال یا آماری تولید نمی‌کنم.\n\n"
        "/help راهنما\n"
        "/status وضعیت سیستم\n"
        "/settings تنظیمات شما"
    )


def help_text(settings: Settings) -> str:
    return (
        "راهنمای CHEF AI\n\n"
        "دستورهای فعال در فاز ۱:\n"
        "/start شروع\n"
        "/help همین راهنما\n"
        "/status وضعیت سیستم و موتورها\n"
        "/settings نمایش تنظیمات شما\n"
        f"/risk 0.5 درصد ریسک هر معامله (سقف {settings.max_risk_per_trade:g}٪ سرمایه)\n"
        f"/leverage 3 اهرم (سقف {settings.default_max_leverage} برابر)\n"
        "/balance 1000 ثبت موجودی حساب (اختیاری) و /balance clear برای حذف\n"
        "/admin پنل مدیریت (فقط ادمین)\n\n"
        "دستورهایی که در فازهای بعدی فعال می‌شوند:\n"
        "/market /scan /signals /performance /analyze /btc /eth /news /watchlist /position /history\n\n"
        "قاعده ثابت: بدون داده معتبر و تأیید کافی سیگنالی صادر نمی‌شود و پاسخ درست «معامله نکن» است."
    )


def status_text(
    *,
    runtime: Any,
    environment: str,
    db_ok: bool,
    schema: int,
    users: int,
    maintenance: bool,
) -> str:
    lines = [
        "وضعیت CHEF AI",
        f"نسخه: {runtime.version}",
        f"محیط: {environment}",
        f"مدت اجرا: {format_uptime(runtime.uptime_seconds())}",
        f"دیتابیس: {'سالم' if db_ok else 'در دسترس نیست'} (نسخه اسکیما {schema})",
        f"کاربران ثبت‌شده: {users}",
        f"حالت تعمیر: {'فعال' if maintenance else 'غیرفعال'}",
        "سفارش‌گذاری واقعی: قفل (در فاز ۱ مجاز نیست)",
        "",
        "موتورها:",
    ]
    lines.extend(f"- {line}" for line in ENGINES)
    if runtime.last_error:
        lines.extend(("", f"آخرین خطای ثبت‌شده: {runtime.last_error}"))
    lines.extend(("", "وضعیت هر موتور فقط وقتی «فعال» می‌شود که واقعاً کار کند."))
    return "\n".join(lines)


def settings_text(values: Mapping[str, Any], settings: Settings) -> str:
    balance = values.get("account_balance")
    balance_line = f"{float(balance):,.2f} USDT" if isinstance(balance, (int, float)) else "ثبت نشده"
    return "\n".join(
        (
            "تنظیمات شما",
            f"ریسک هر معامله: {float(values['risk_per_trade_pct']):g}٪ سرمایه (سقف {settings.max_risk_per_trade:g}٪)",
            f"اهرم مجاز: {int(values['max_leverage'])} (سقف {settings.default_max_leverage})",
            f"حداکثر معامله همزمان: {int(values['max_open_positions'])}",
            f"حد ضرر روزانه: {float(values['daily_loss_limit_pct']):g}٪",
            f"موجودی حساب: {balance_line}",
            "",
            "تغییر: /risk 0.5 | /leverage 3 | /balance 1000 | /balance clear",
            RISK_LOCK_NOTE,
        )
    )


def risk_updated(value: float, cap: float) -> str:
    return f"ریسک هر معامله روی {value:g}٪ سرمایه ثبت شد (سقف مجاز {cap:g}٪)."


def leverage_updated(value: int, cap: int) -> str:
    return f"اهرم روی {value} ثبت شد (سقف {cap}). اهرم جای محاسبه حجم بر اساس ریسک را نمی‌گیرد."


def balance_updated(value: float) -> str:
    return f"موجودی حساب روی {value:,.2f} USDT ثبت شد. از آن فقط برای محاسبه حجم در فاز ۶ استفاده می‌شود."


def balance_cleared() -> str:
    return "موجودی ثبت‌شده حذف شد."


def number_expected(hint: str) -> str:
    return f"عدد معتبر بفرست. نمونه: {hint}"


def admin_panel(*, users: int, maintenance: bool, schema: int, events: list[dict[str, Any]]) -> str:
    lines = [
        "پنل مدیریت CHEF AI",
        f"کاربران ثبت‌شده: {users}",
        f"نسخه اسکیما: {schema}",
        f"حالت تعمیر: {'فعال' if maintenance else 'غیرفعال'}",
        "",
        "دستورها:",
        "/maintenance on توقف اضطراری پاسخ‌دهی به کاربران عادی",
        "/maintenance off بازگرداندن سرویس",
        "",
        "آخرین رخدادها:",
    ]
    if events:
        lines.extend(f"- {_format_time(event.get('created_at'))} | {event.get('kind')}" for event in events)
    else:
        lines.append("- رخدادی ثبت نشده")
    return "\n".join(lines)


def unavailable(command: str, phase: int, reason: str) -> str:
    return (
        f"/{command} در فاز {phase} فعال می‌شود.\n"
        f"{reason}\n"
        "تا آن زمان CHEF هیچ عدد، قیمت یا سیگنالی از خودش نمی‌سازد."
    )


def _format_time(value: Any) -> str:
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)[:16]
