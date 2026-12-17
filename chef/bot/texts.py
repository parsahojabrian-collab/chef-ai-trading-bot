"""Every user-facing string. Handlers compose nothing themselves."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from functools import wraps
from typing import Any

from chef.bot import ui
from chef.config import Settings
from chef.derivatives import book_reading, funding_reading, oi_reading
from chef.news import (
    ETF_FLOWS_UNAVAILABLE,
    KIND_LABELS,
    TOKEN_UNLOCKS_UNAVAILABLE,
)
from chef.scanner.models import ALERT_LABELS
from chef.services.runtime import format_uptime
from chef.signal_engine import ACTIVE, NO_TRADE, WAIT

RISK_LOCK_NOTE = (
    "CHEF موجودی یا ریسک شما را حدس نمی‌زند؛ هر عددی که ثبت کنید فقط برای محاسبه حجم معامله استفاده می‌شود."
)

NOT_ADMIN = "این دستور فقط برای ادمین است."
RATE_LIMITED = "تعداد درخواست‌ها زیاد است. یک دقیقه صبر کن و دوباره تلاش کن."
MAINTENANCE_USER = "سیستم موقتاً در حالت تعمیر است. لطفاً بعداً تلاش کن."
GENERIC_ERROR = "خطایی در پردازش درخواست رخ داد. جزئیات در لاگ سرور ثبت شد؛ دوباره تلاش کن."
UNKNOWN_COMMAND = "این دستور را نمی‌شناسم. فهرست دستورها: /help"


def _engine_line(
    label: str,
    phase: str,
    status: Mapping[str, Any] | None,
    *,
    stamp_key: str,
    stamp_label: str,
) -> str:
    """An engine that never ran says «بدون اجرا»; «خطا» only when it really failed."""
    if status is None:
        return f"{label}: {phase} — پیکربندی نشده"
    if status.get("ok"):
        stamp = status.get(stamp_key)
        when = _format_ms(int(stamp)) if stamp else "بدون زمان"
        return f"{label}: {phase} — فعال ({stamp_label}: {when})"
    error = status.get("last_error")
    if error:
        return f"{label}: {phase} — خطا: {error}"
    return f"{label}: {phase} — بدون اجرا"


def engines(
    market_status: Mapping[str, Any] | None,
    analysis_status: Mapping[str, Any] | None = None,
    derivatives_status: Mapping[str, Any] | None = None,
    signal_status: Mapping[str, Any] | None = None,
    risk_status: Mapping[str, Any] | None = None,
    news_status: Mapping[str, Any] | None = None,
    backtest_status: Mapping[str, Any] | None = None,
    scanner_status: Mapping[str, Any] | None = None,
    analyst_status: Mapping[str, Any] | None = None,
) -> list[str]:
    """One line per engine. «فعال» only when the engine really answered."""
    return [
        _engine_line("داده بازار", "فاز ۲", market_status, stamp_key="last_ok_ms", stamp_label="آخرین داده"),
        _engine_line(
            "تحلیل تکنیکال و ساختار",
            "فاز ۳",
            analysis_status,
            stamp_key="last_at_ms",
            stamp_label="آخرین تحلیل",
        ),
        _engine_line(
            "مشتقات و نقدینگی",
            "فاز ۴",
            derivatives_status,
            stamp_key="last_ok_ms",
            stamp_label="آخرین داده",
        ),
        _engine_line(
            "موتور سیگنال",
            "فاز ۵",
            signal_status,
            stamp_key="last_at_ms",
            stamp_label="آخرین ارزیابی",
        ),
        _engine_line(
            "موتور ریسک و حجم",
            "فاز ۶",
            risk_status,
            stamp_key="last_at_ms",
            stamp_label="آخرین محاسبه",
        ),
        _engine_line(
            "اخبار و رویدادها",
            "فاز ۷",
            news_status,
            stamp_key="last_at_ms",
            stamp_label="آخرین دریافت",
        ),
        _engine_line(
            "بک‌تست و پیپر تریدینگ",
            "فاز ۸",
            backtest_status,
            stamp_key="last_at_ms",
            stamp_label="آخرین اجرا",
        ),
        _engine_line(
            "اسکن خودکار بازار",
            "فاز ۹",
            scanner_status,
            stamp_key="last_at_ms",
            stamp_label="آخرین اسکن",
        ),
        _engine_line(
            "تحلیل‌گر هوشمند",
            "فاز ۱۰",
            analyst_status,
            stamp_key="last_at_ms",
            stamp_label="آخرین پاسخ",
        ),
    ]


def welcome(name: str | None = None) -> str:
    who = f" {name}" if name else ""
    return (
        f"سلام{who}. من CHEF AI هستم.\n\n"
        "بازار:\n"
        "قیمت، حجم، فاندینگ، Open Interest، دفتر سفارش و نقدینگی از Binance USD-M؛ "
        "هر عدد با زمان دریافت.\n\n"
        "تحلیل:\n"
        "ساختار، ناحیه‌ها، ستاپ، حد ضرر، تارگت و R:R خالص؛ بدون تأیید کافی پاسخ «معامله نکن» است.\n\n"
        "شروع:\n"
        "دکمه‌های زیر همین پیام میان‌برها هستند و /help فهرست کامل را می‌دهد.\n\n"
        "سفارش‌گذاری واقعی در این نسخه قفل است."
    )


def help_text(settings: Settings) -> str:
    return (
        "راهنمای CHEF AI\n\n"
        "میان‌برها:\n"
        "دکمه‌های زیر پیام‌های اصلی همان صفحه‌ها را باز می‌کنند؛ نوشتن دستور لازم نیست.\n\n"
        "بازار و داده:\n"
        "/market نمای بازار USD-M از Binance\n"
        "/btc و /eth قیمت و فاندینگ و OI بیت‌کوین و اتریوم\n"
        "/analyze BTCUSDT داده یک ارز مشخص\n"
        "/flow BTCUSDT مشتقات، نقدینگی و دفتر سفارش\n\n"
        "تحلیل و سیگنال:\n"
        "/signal BTCUSDT ستاپ با حد ضرر، تارگت و R:R خالص\n"
        "/signals آخرین سیگنال‌های ثبت‌شده\n"
        "/scan [تعداد] اسکن بازار و رتبه‌بندی شواهد\n"
        "/watchlist [add|remove SYMBOL] ارزهای تحت نظر و هشدارها\n\n"
        "ریسک و حجم:\n"
        "/position BTCUSDT محاسبه حجم از ریسک شما\n"
        f"/risk 0.5 درصد ریسک هر معامله (سقف {settings.max_risk_per_trade:g}٪ سرمایه)\n"
        f"/leverage 3 اهرم (سقف {settings.default_max_leverage} برابر)\n"
        "/balance 1000 ثبت موجودی حساب (اختیاری) و /balance clear برای حذف\n\n"
        "نتیجه و گزارش:\n"
        "/backtest BTCUSDT 1h بک‌تست و ارزیابی\n"
        "/paper و /performance پیپر تریدینگ و نتیجه\n"
        "/news [SYMBOL] اخبار با منبع و زمان\n"
        "/report daily|weekly گزارش روزانه یا هفتگی\n\n"
        "تحلیل‌گر:\n"
        "/ask پرسش آزاد؛ یا مستقیم بنویس، مثل «الان سیگنال داریم؟» و «بیت‌کوین رو تحلیل کن».\n\n"
        "سیستم:\n"
        "/start شروع\n"
        "/help همین راهنما\n"
        "/status وضعیت سیستم و موتورها\n"
        "/settings نمایش تنظیمات شما\n"
        "/admin پنل مدیریت (فقط ادمین)\n"
        "/dev tests اجرای تست‌های پروژه روی همین نسخه (فقط ادمین)\n\n"
        "قاعده ثابت:\n"
        "بدون داده معتبر و تأیید کافی سیگنالی صادر نمی‌شود و پاسخ درست «معامله نکن» است."
    )


def status_text(
    *,
    runtime: Any,
    environment: str,
    db_ok: bool,
    schema: int,
    users: int,
    maintenance: bool,
    market: Mapping[str, Any] | None = None,
    analysis: Mapping[str, Any] | None = None,
    derivatives: Mapping[str, Any] | None = None,
    signals: Mapping[str, Any] | None = None,
    risk: Mapping[str, Any] | None = None,
    news: Mapping[str, Any] | None = None,
    backtest: Mapping[str, Any] | None = None,
    scanner: Mapping[str, Any] | None = None,
    analyst: Mapping[str, Any] | None = None,
) -> str:
    lines = [
        "وضعیت CHEF AI",
        f"نسخه: {runtime.version}",
        f"محیط: {environment}",
        f"مدت اجرا: {format_uptime(runtime.uptime_seconds())}",
        f"دیتابیس: {'سالم' if db_ok else 'در دسترس نیست'} (نسخه اسکیما {schema})",
        f"کاربران ثبت‌شده: {users}",
        f"حالت تعمیر: {'فعال' if maintenance else 'غیرفعال'}",
        "سفارش‌گذاری واقعی: قفل (در این نسخه مجاز نیست)",
        "",
        "موتورها:",
    ]
    lines.extend(
        f"- {line}"
        for line in engines(
            market, analysis, derivatives, signals, risk, news, backtest, scanner, analyst
        )
    )
    if runtime.last_error:
        lines.extend(("", f"آخرین خطای ثبت‌شده: {runtime.last_error}"))
    lines.extend(
        (
            "",
            "وضعیت هر موتور فقط وقتی «فعال» می‌شود که واقعاً کار کند؛ «بدون اجرا» یعنی از "
            "زمان استارت همین نسخه اجرا نشده و خطا نیست.",
        )
    )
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



def market_unavailable(reason: str) -> str:
    return (
        "داده بازار در دسترس نیست، پس هیچ عددی نشان نمی‌دهم.\n"
        f"دلیل: {reason}\n"
        "داده قدیمی یا حدسی جای داده زنده را نمی‌گیرد."
    )


def market_overview(rows: Sequence[Any], *, fetched_at_ms: int) -> str:
    if not rows:
        return market_unavailable("پاسخ صرافی خالی بود")
    lines = [
        "نمای بازار USD-M (مرتب بر اساس حجم ۲۴ ساعته)",
        f"زمان دریافت داده: {_format_ms(fetched_at_ms)}",
        "",
    ]
    for row in rows:
        lines.append(
            f"{row.symbol}: {_price(row.mark_price)} | "
            f"{_pct(row.price_change_pct_24h)} | "
            f"فاندینگ {_funding(row.funding_rate)} | "
            f"حجم {_volume(row.quote_volume_24h)}"
        )
    lines.extend(("", "این‌ها داده خام صرافی‌اند، نه سیگنال. تحلیل ساختار در فاز ۳ و ستاپ در فاز ۵."))
    return "\n".join(lines)


def market_asset(row: Any, candles: Sequence[Any]) -> str:
    lines = [
        f"{row.symbol} — داده Binance USD-M",
        f"زمان دریافت: {_format_ms(row.fetched_at_ms)}",
        f"مارک پرایس: {_price(row.mark_price)}",
        f"آخرین قیمت: {_price(row.last_price)}",
        f"تغییر ۲۴ ساعته: {_pct(row.price_change_pct_24h)}",
        f"حجم ۲۴ ساعته: {_volume(row.quote_volume_24h)}",
        f"فاندینگ: {_funding(row.funding_rate)} (بعدی: {_format_ms(row.next_funding_time_ms)})",
        f"Open Interest: {_count(row.open_interest)}",
        f"خرید/فروش: {_price(row.bid)} / {_price(row.ask)} (اسپرد {_pct(row.spread_pct)})",
    ]
    last = candles[-1] if candles else None
    if last is not None:
        lines.append(
            f"آخرین کندل بسته‌شده: باز {_price(last.open)}، بسته {_price(last.close)}، "
            f"زمان بسته‌شدن {_format_ms(last.close_time_ms)}"
        )
    else:
        lines.append("کندل بسته‌شده‌ای دریافت نشد.")
    lines.extend(("", "این‌ها داده‌اند، نه سیگنال؛ تحلیل روند در فاز ۳ و ستاپ در فاز ۵."))
    return "\n".join(lines)


def market_analysis(symbol: str, info: Any, row: Any, candles: Sequence[Any]) -> str:
    lines = [
        f"داده بازار {symbol}",
        f"زمان دریافت: {_format_ms(row.fetched_at_ms)}",
        f"مارک پرایس: {_price(row.mark_price)} | آخرین: {_price(row.last_price)}",
        f"تغییر ۲۴ ساعته: {_pct(row.price_change_pct_24h)} | حجم: {_volume(row.quote_volume_24h)}",
        f"فاندینگ: {_funding(row.funding_rate)} | Open Interest: {_count(row.open_interest)}",
        f"اسپرد: {_pct(row.spread_pct)}",
        f"قرارداد: {info.contract_type} | وضعیت: {info.status}",
        f"دقت قیمت: {info.price_precision} رقم | گام حجم: {_price(info.step_size)} | "
        f"حداقل سفارش: {_price(info.min_notional)}",
    ]
    if candles:
        lines.append("کندل‌های ۴ ساعته بسته‌شده (قدیم به جدید):")
        lines.extend(
            f"- بسته {_price(candle.close)} | حجم {_volume(candle.volume)} | {_format_ms(candle.close_time_ms)}"
            for candle in candles[-3:]
        )
    else:
        lines.append("کندل بسته‌شده‌ای دریافت نشد.")
    lines.extend(
        (
            "",
            "این خروجی فقط داده صرافی است. سیگنال، ساختار و R:R در فازهای ۳ تا ۶ ساخته می‌شوند.",
        )
    )
    return "\n".join(lines)


def _format_ms(value: int | None) -> str:
    if not value:
        return "نامشخص"
    stamp = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    return stamp.strftime("%Y-%m-%d %H:%M UTC")


def _price(value: float | None) -> str:
    if value is None:
        return "—"
    if abs(value) >= 1000:
        return f"{value:,.2f}"
    if abs(value) >= 1:
        return f"{value:,.4f}"
    return f"{value:.8f}"


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:+.2f}٪"


def _funding(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:+.4f}٪"


def _count(value: float | None) -> str:
    return "—" if value is None else f"{value:,.2f}"


def _volume(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2f}B"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 1_000:
        return f"{value / 1_000:.2f}K"
    return f"{value:,.0f}"



DIRECTION_FA = {
    "up": "صعودی",
    "down": "نزولی",
    "range": "رنج",
    "mixed": "مخلوط",
    "unknown": "نامشخص",
}

ZONE_FA = {
    "fvg-bull": "FVG صعودی",
    "fvg-bear": "FVG نزولی",
    "ob-bull": "Order Block صعودی",
    "ob-bear": "Order Block نزولی",
    "support": "حمایت",
    "resistance": "مقاومت",
}


def technical_analysis(picture: Any) -> str:
    lines = [
        f"تحلیل تکنیکال و ساختار {picture.symbol}",
        f"جهت تایم‌فریم بالاتر: {DIRECTION_FA.get(picture.bias, 'نامشخص')}"
        f" (منبع: {', '.join(picture.bias_sources) or 'داده کافی نیست'})",
        "",
    ]
    for interval in ("4h", "1h", "15m", "5m"):
        view = picture.views.get(interval)
        if view is None:
            continue
        parts = [
            f"{interval}: {DIRECTION_FA.get(view.direction, 'نامشخص')}",
            f"ساختار {DIRECTION_FA.get(view.structure, 'نامشخص')}",
        ]
        if view.last_event:
            parts.append(view.last_event)
        if view.rsi is not None:
            parts.append(f"RSI {view.rsi:.1f}")
        if view.macd is not None:
            parts.append(f"MACD {view.macd:+.4f}")
        if view.atr is not None:
            parts.append(f"ATR {view.atr:g}")
        if view.fisher is not None and view.trigger is not None:
            parts.append(f"Fisher {view.fisher:.2f}/{view.trigger:.2f}")
        lines.append(" | ".join(parts))

    if picture.zones:
        lines.extend(("", "نواحی مهم ۱ ساعته (ورود و تارگت فقط روی همین‌ها):"))
        for zone in picture.zones[:5]:
            if zone.low == zone.high:
                lines.append(f"- {ZONE_FA.get(zone.kind, zone.kind)}: {_price(zone.low)}")
            else:
                lines.append(
                    f"- {ZONE_FA.get(zone.kind, zone.kind)}: {_price(zone.low)} تا {_price(zone.high)}"
                )

    intraday = getattr(picture, "intraday_zones", ())
    if intraday:
        lines.extend(("", "نواحی ۱۵ دقیقه (فقط زمینه؛ ورود روی آن‌ها نه):"))
        for zone in intraday[:3]:
            if zone.low == zone.high:
                lines.append(f"- {ZONE_FA.get(zone.kind, zone.kind)}: {_price(zone.low)}")
            else:
                lines.append(
                    f"- {ZONE_FA.get(zone.kind, zone.kind)}: {_price(zone.low)} تا {_price(zone.high)}"
                )

    lines.extend(("", "تأییدهای مستقل (هر خانواده یک بار):"))
    if picture.confirmations:
        lines.extend(f"- {group}: {evidence}" for group, evidence in picture.confirmations.items())
    else:
        lines.append("- هیچ تأیید مستقلی شکل نگرفته")

    if picture.conflicts:
        lines.extend(("", "تناقض‌ها:"))
        lines.extend(f"- {item}" for item in picture.conflicts)

    if picture.invalidation:
        lines.extend(("", "نقاط ابطال:"))
        lines.extend(f"- {item}" for item in picture.invalidation)
    if picture.opposing:
        lines.extend(("", picture.opposing))
    if picture.notes:
        lines.extend(("", "یادداشت داده:"))
        lines.extend(f"- {note}" for note in picture.notes)

    lines.extend(
        (
            "",
            "این تحلیل است، نه سیگنال. RSI و MACD یک خانواده‌اند و دو تأیید شمرده نمی‌شوند؛ "
            "تصمیم ورود و R:R در فاز ۵ و حجم معامله در فاز ۶ ساخته می‌شوند.",
        )
    )
    return "\n".join(lines)



def flow_text(flow: Any, market: Any, liquidation_note: str) -> str:
    changes = flow.oi_change_pct

    def change(label: str) -> str:
        value = changes.get(label)
        return "—" if value is None else f"{value:+.2f}٪"

    lines = [
        f"داده مشتقات و نقدینگی {flow.symbol}",
        f"زمان دریافت: {_format_ms(flow.fetched_at_ms)}",
        (
            f"Open Interest: {_count(flow.open_interest)}"
            f" | تغییر ۱ ساعت: {change('1h')}"
            f" | ۴ ساعت: {change('4h')}"
            f" | ۲۴ ساعت: {change('24h')}"
        ),
        (
            f"فاندینگ: {_funding(flow.funding_rate)}"
            f" (زمان: {_format_ms(flow.funding_time_ms)})"
        ),
        (
            f"Taker Buy/Sell: {_ratio(flow.taker_buy_sell_ratio)}"
            f" | خرید {_volume(flow.taker_buy_volume)}"
            f" | فروش {_volume(flow.taker_sell_volume)}"
        ),
        (
            f"CVD از تیکر‌های کندل ۱۵ دقیقه: {_count(flow.cvd)}"
            f" | تغییر ۱ ساعت: {_count(flow.cvd_change)}"
            f" ({flow.cvd_candles} کندل بسته)"
        ),
        (
            f"دفتر سفارش: اسپرد {_pct(flow.spread_pct)}"
            f" | عدم تعادل {_ratio(flow.book_imbalance)}"
            f" | عمق خرید {_volume(flow.bid_liquidity)}"
            f" | عمق فروش {_volume(flow.ask_liquidity)}"
        ),
    ]

    from chef.derivatives import book_reading, funding_reading, oi_reading

    lines.extend(
        (
            "",
            f"خوانش قیمت و OI: {oi_reading(market.price_change_pct_24h, flow)}",
            f"خوانش فاندینگ: {funding_reading(flow)}",
            f"خوانش دفتر: {book_reading(flow)}",
        )
    )
    if flow.notes:
        lines.extend(("", "یادداشت داده:"))
        lines.extend(f"- {note}" for note in flow.notes)
    lines.extend(
        (
            "",
            f"لیکوییدیشن: {liquidation_note}",
            "",
            "این‌ها داده‌اند، نه سیگنال. قیمت و OI فقط در کنار ساختار قیمت معنا دارند؛ "
            "قیمت و فاندینگ یا دفتر لحظه‌ای به‌تنهایی مبنای تصمیم نیستند. "
            "تصمیم ورود و R:R در فاز ۵ و حجم معامله در فاز ۶ ساخته می‌شوند.",
        )
    )
    return "\n".join(lines)


def _ratio(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"



def signal_text(
    decision: Any,
    market: Any,
    settings: Settings,
    tracked: Sequence[Any] = (),
    *,
    news_note: str | None = None,
) -> str:
    """The standard signal layout; every number comes from the evaluated candidate."""
    direction = decision.direction.upper() if decision.direction else "—"
    lines = [
        "CHEF AI | SIGNAL",
        f"Symbol: {decision.symbol}",
        f"Direction: {direction}",
        f"Status: {decision.status}",
        "Timeframe: 1h setup and entry / 5m entry confirmation",
    ]
    if news_note:
        lines.append(f"News Check: {news_note}")
    candidate = decision.candidate
    if candidate is not None:
        lines.extend(
            (
                f"Entry Zone: {_price(candidate.entry_low)} تا {_price(candidate.entry_high)}",
                f"Entry Confirmation: {candidate.trigger or 'شکل نگرفته'}",
                f"Stop Loss: {_price(candidate.stop_loss)}",
                f"TP1: {_price(candidate.tp1)}",
                f"TP2: {_price(candidate.tp2)}",
                (
                    "Targets Source: نواحی مقابل"
                    if candidate.targets_from_levels
                    else "Targets Source: ضریب R (ناحیه مقابل وجود نداشت)"
                ),
                (
                    f"Risk / Reward: {_rr(candidate.net_rr)} "
                    f"(ناخالص {candidate.gross_rr:.2f}، پس از کارمزد و اسلیپیج)"
                ),
                f"Market Structure: {candidate.confirmations.get('ساختار', 'بدون تأیید هم‌جهت')}",
                f"Liquidity Analysis: ناحیه معاملاتی {candidate.zone_kind}",
                f"Volume Analysis: {candidate.confirmations.get('حجم و VWAP', 'بدون تأیید')}",
                f"Derivatives Analysis: {candidate.confirmations.get('مشتقات', 'بدون تأیید')}",
                f"Opposing Scenario: {candidate.opposing or 'بدون تعریف'}",
                (
                    "Invalidation Conditions: "
                    + (" | ".join(candidate.invalidation) or "بدون سطح ابطال مشخص")
                ),
            )
        )
    else:
        lines.append("Entry Zone: ندارد")

    if decision.reasons:
        lines.append("دلایل وضعیت:")
        lines.extend(f"- {reason}" for reason in decision.reasons)

    if decision.status == ACTIVE:
        lines.append("تصمیم: ستاپ کامل است؛ ورود فقط با حد ضرر همین پیام و حجم فاز ۶.")
    elif decision.status == WAIT:
        lines.append("تصمیم: معامله نکن؛ تا تکمیل تأییدها صبر کن.")
    else:
        lines.append("تصمیم: معامله نکن (NO TRADE).")

    if tracked:
        lines.extend(("", "پیگیری سیگنال‌های قبلی:"))
        lines.extend(f"- {item.get('id')}: {item.get('status')}" for item in tracked)

    lines.extend(
        (
            f"Risk Recommendation: {decision.risk_pct:g}٪ از سرمایه "
            f"(سقف {settings.max_risk_per_trade:g}٪) — پیشنهاد، نه دستور",
            f"Data Timestamp: {_format_ms(market.fetched_at_ms)}",
            "Confidence: اعلام نمی‌شود (مدل کالیبره و پشتوانه آماری نداریم)",
            "",
            "این ستاپ است، نه وعده سود؛ هیچ سود قطعی یا نرخ برد تضمینی وجود ندارد. "
            "حجم معامله بر اساس ریسک در فاز ۶ محاسبه می‌شود.",
        )
    )
    return "\n".join(lines)


def signal_list(rows: Sequence[Any]) -> str:
    if not rows:
        return "سیگنالی ثبت نشده است."
    lines = ["سیگنال‌های اخیر:"]
    for row in rows:
        lines.append(
            f"- {_format_ms(int(row['created_at_ms']))} | {row['symbol']} | "
            f"{str(row['direction']).upper()} | {row['status']} | "
            f"ورود {_price(row['entry_ref'])} | حد ضرر {_price(row['stop_loss'])} | "
            f"R:R خالص {float(row['net_rr']):.2f}"
        )
    lines.extend(("", "وضعیت هر سیگنال فقط از کندل‌های بسته بعد از صدور تغییر می‌کند."))
    return "\n".join(lines)



def _rr(value: float) -> str:
    """A net ratio that cannot pay for its own costs is not shown as a ratio."""
    if value <= 0:
        return "بی‌معنی (پاداش کمتر از هزینه‌ها)"
    return f"خالص {value:.2f} : ۱"



def position_text(plan: Any, settings: Settings) -> str:
    """The sizing result: every input, every cost, and why it was refused."""
    lines = [
        f"محاسبه حجم {plan.symbol} ({plan.direction.upper()})",
        f"وضعیت: {'قابل اجرا' if plan.status == 'OK' else 'رد شد'}",
    ]
    if plan.status == "OK":
        lines.extend(
            (
                f"موجودی ثبت‌شده: {plan.balance:,.2f} USDT",
                (
                    f"ریسک: {plan.risk_pct:g}٪ = {plan.risk_amount:,.2f} USDT "
                    f"(سقف {settings.max_risk_per_trade:g}٪)"
                ),
                (
                    f"ورود: {_price(plan.entry)} | حد ضرر: {_price(plan.stop)} | "
                    f"فاصله: {plan.stop_distance_pct:.2f}٪"
                ),
                f"حجم: {plan.quantity:g} | ارزش سفارش: {plan.notional:,.2f} USDT",
                f"مارجین با اهرم {plan.leverage}: {plan.margin:,.2f} USDT",
                (
                    f"کارمزد: {plan.fees:,.2f} | اسلیپیج تخمینی: {plan.slippage:,.2f} | "
                    f"جمع هزینه: {plan.total_cost:,.2f}"
                ),
                f"حداکثر ضرر با هزینه: {plan.max_loss:,.2f} USDT",
                f"سود انتظاری در TP1: {plan.expected_profit:,.2f} USDT",
            )
        )
    else:
        lines.append("دلایل رد:")
        lines.extend(f"- {reason}" for reason in plan.reasons)

    if plan.notes:
        lines.extend(("", "یادداشت:"))
        lines.extend(f"- {note}" for note in plan.notes)
    lines.extend(
        (
            "",
            "این محاسبه است، نه سفارش؛ ثبت سفارش واقعی در فاز ۱ مجاز نیست. "
            "اهرم جای محاسبه حجم بر اساس ریسک را نمی‌گیرد و حجم هرگز برای جبران ضرر افزایش نمی‌یابد.",
        )
    )
    return "\n".join(lines)



def news_unavailable(reason: str) -> str:
    return (
        "منابع خبری در دسترس نیستند، پس خبری نمایش نمی‌دهم.\n"
        f"دلیل: {reason}\n"
        "هیچ خبر قدیمی به‌جای خبر جدید و هیچ خبری بدون منبع نمایش داده نمی‌شود."
    )


def news_text(
    items: Sequence[Any], *, symbol: str | None, etf_note: str, unlock_note: str
) -> str:
    lines = [f"اخبار بازار{f' ({symbol})' if symbol else ''}"]
    if not items:
        if symbol:
            lines.append(
                f"خبری با اشاره مستقیم به {symbol} در بازه انتخابی نبود؛ "
                "/news را بدون فیلتر ببین."
            )
        else:
            lines.append("خبر تازه‌ای از منابع عمومی در بازه انتخابی نیامد.")
    for item in items:
        affected = item.get("affected") or "نامشخص"
        event = item.get("event_at_ms")
        lines.extend(
            (
                (
                    f"- {_format_ms(int(item['published_at_ms']))} | {item['source']} | "
                    f"{KIND_LABELS.get(str(item['kind']), item['kind'])}"
                ),
                f"  {item['title']}",
                f"  اعتبار منبع: {item['reliability']} | اثر احتمالی: {item['effect']}",
                f"  ارزهای تحت تأثیر: {affected}",
                (
                    f"  زمان وقوع: {_format_ms(int(event))}"
                    if event is not None
                    else "  زمان وقوع: در متن خبر اعلام شده و جدا از زمان انتشار است"
                ),
            )
        )
    lines.extend(
        (
            "",
            f"ETF Flow: {etf_note}",
            f"Token Unlock: {unlock_note}",
            "",
            "هر خبر با زمان انتشار خودش نمایش داده می‌شود و خبر قدیمی به‌جای خبر جدید جا زده نمی‌شود. "
            "یک خبر به‌تنهایی دستور خرید یا فروش نیست؛ در رویدادهای پرریسک، WAIT یا NO TRADE درست است.",
        )
    )
    return "\n".join(lines)



def position_no_trade(symbol: str) -> str:
    return (
        f"آخرین ارزیابی {symbol} وضعیت NO TRADE دارد، پس حجم معنی ندارد.\n"
        "ستاپ رد شده است؛ با دلیل‌های همان پیام /signal می‌توانی ببینی چه چیزی کم بود. "
        "اول باید ستاپ به WAIT یا ACTIVE برسد."
    )



def _metrics_line(label: str, value: Any) -> str:
    if value.trades == 0:
        return f"{label}: معامله‌ای ثبت نشد"
    profit_factor = "—" if value.profit_factor is None else f"{value.profit_factor:.2f}"
    return (
        f"{label}: {value.trades} معامله | برد {value.win_rate:.1f}٪ | PF {profit_factor} | "
        f"انتظار {value.expectancy_r:+.2f}R | حداکثر افت {value.max_drawdown_r:.2f}R | "
        f"ضرر متوالی {value.consecutive_losses}"
    )


def backtest_text(
    *,
    symbol: str,
    interval: str,
    params: Any,
    in_sample: Any,
    out_sample: Any,
    notes: Sequence[str],
    status: str,
    candles: int,
) -> str:
    lines = [
        f"بک‌تست {symbol} {interval} — {params.version}",
        (
            f"کندل بسته: {candles} | کارمزد {params.fee_pct:g}٪ هر طرف | "
            f"اسلیپیج {params.slippage_pct:g}٪ | حد ضرر {params.stop_atr:g}×ATR | "
            f"تارگت {params.reward_r:g}R"
        ),
        _metrics_line("درون‌زمانی", in_sample),
        _metrics_line("بیرون‌زمانی", out_sample),
        f"وضعیت استراتژی: {status}",
    ]
    if notes:
        lines.extend(("", "یادداشت:"))
        lines.extend(f"- {note}" for note in notes)
    lines.extend(
        (
            "",
            "بدون Lookahead: سیگنال فقط از کندل بسته و ورود از کندل بعدی. "
            "بدون Survivorship bias: یک نماد ثابت و بدون حذف معاملات بازنده. "
            "فاندینگ در بک‌تست لحاظ نشده چون داده تاریخی آن در دسترس نیست؛ "
            "هیچ نتیجه‌ای برای خوش‌آمدن با Win Rate حذف یا دستکاری نشده است.",
        )
    )
    return "\n".join(lines)


def paper_text(closed: Sequence[Any]) -> str:
    if not closed:
        return "پوزیشن پیپر بازی بسته نشد؛ حد ضرر یا تارگت لمس نشده است."
    lines = ["پوزیشن‌های پیپر بسته‌شده:"]
    for row in closed:
        lines.append(
            f"- {row['symbol']} {str(row['direction']).upper()} | {row['outcome']} | "
            f"سود/زیان {float(row['pnl_usd']):+,.2f} USDT ({float(row['net_r']):+.2f}R)"
        )
    return "\n".join(lines)


def performance_text(stats: Mapping[str, Any]) -> str:
    if not stats.get("trades"):
        return "هنوز معامله بسته‌شده‌ای برای ارزیابی ثبت نشده است."
    profit_factor = stats.get("profit_factor")
    expectancy = stats.get("expectancy_r")
    lines = [
        "ارزیابی عملکرد پیپر",
        f"معاملات: {stats['trades']} | برد: {stats['wins']} ({stats['win_rate']:.1f}٪)",
        f"Profit Factor: {'—' if profit_factor is None else f'{profit_factor:.2f}'}",
        f"Expectancy: {'—' if expectancy is None else f'{expectancy:+.2f}R'}",
        f"سود/زیان خالص: {stats['net_pnl']:+,.2f} USDT",
        f"حداکثر افت: {stats['max_drawdown']:,.2f} USDT",
        f"بیشترین ضرر متوالی: {stats['consecutive_losses']}",
    ]
    lines.extend(
        (
            "",
            "این اعداد از معاملات ثبت‌شده محاسبه شده‌اند؛ هیچ معامله بازنده‌ای حذف نشده است. "
            "Win Rate تنها معیار نیست و بدون تعداد کافی معامله، معنای آماری ندارد.",
        )
    )
    return "\n".join(lines)



def _rr_value(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def _atr_multiple(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}×ATR"


def scan_busy() -> str:
    return "اسکن قبلی هنوز تمام نشده است؛ نتیجه همان اسکن را چند لحظه بعد ببین."


def scan_too_soon(seconds: float) -> str:
    return (
        f"اسکن بعدی {max(int(seconds), 1)} ثانیه دیگر ممکن است. "
        "اسکن پشت سر هم سهمیه درخواست صرافی را می‌سوزاند."
    )


def scan_text(summary: Any, settings: Settings) -> str:
    """The scan report: evidence order, the rejects and their reasons."""
    lines = [
        "اسکن بازار USD-M",
        (
            f"زمان: {_format_ms(summary.finished_at_ms)} | "
            f"نمادهای بررسی‌شده: {summary.scanned}"
        ),
        (
            f"فرصت‌ها: {len(summary.opportunities)} | ACTIVE: {len(summary.active)} | "
            f"WAIT: {len(summary.waiting)} | ردشده: {len(summary.rejected)}"
        ),
    ]
    if summary.opportunities:
        lines.extend(("", "بهترین فرصت‌ها (مرتب بر کیفیت شواهد):"))
        for index, item in enumerate(summary.opportunities[: settings.scan_top_results], start=1):
            lines.append(
                f"{index}) {item.symbol} {str(item.direction or '—').upper()} | {item.status} | "
                f"R:R خالص {_rr_value(item.net_rr)} | فاصله {_atr_multiple(item.distance_atr)} | "
                f"تأییدها {item.confirmations} | امتیاز {item.score:.2f}"
            )
            if item.reason:
                lines.append(f"   دلیل: {item.reason}")
    else:
        lines.extend(
            ("", "در حال حاضر ستاپی با تأیید کافی و R:R مناسب پیدا نشد. معامله نکن.")
        )

    if summary.rejected:
        shown = summary.rejected[: settings.scan_top_results]
        lines.extend(("", "ردشده‌ها:"))
        lines.extend(f"- {item.symbol}: {item.reason}" for item in shown)
        hidden = len(summary.rejected) - len(shown)
        if hidden > 0:
            lines.append(
                f"- و {hidden} نماد دیگر هم رد شد. برای دیدن دلیل همه، "
                f"SCAN_TOP_RESULTS را بالاتر از {settings.scan_top_results} بگذار."
            )
    if summary.notes:
        lines.extend(("", "یادداشت:"))
        lines.extend(f"- {note}" for note in summary.notes)
    lines.extend(
        (
            "",
            "این رتبه‌بندی احتمال موفقیت نیست؛ فقط ترتیب کیفیت شواهد است. "
            "ورود فقط با ستاپ ACTIVE و حجم با /position ساخته می‌شود.",
        )
    )
    return "\n".join(lines)


def watchlist_text(symbols: Sequence[str]) -> str:
    if not symbols:
        return (
            "واچ‌لیست خالی است.\n"
            "افزودن: /watchlist add BTC\n"
            "هشدارها فقط برای ارزهای همین فهرست فرستاده می‌شود."
        )
    lines = ["واچ‌لیست شما:"]
    lines.extend(f"- {symbol}" for symbol in symbols)
    lines.extend(
        ("", "افزودن: /watchlist add ETH | حذف: /watchlist remove BTC")
    )
    return "\n".join(lines)


def watchlist_usage() -> str:
    return "استفاده: /watchlist add BTC یا /watchlist remove BTC | /watchlist برای دیدن فهرست"


def watch_added(symbol: str) -> str:
    return (
        f"{symbol} به واچ‌لیست اضافه شد. "
        "هشدار نزدیک‌شدن به ورود، تأیید، ابطال و رسیدن به تارگت برای همین ارز فرستاده می‌شود."
    )


def watch_removed(symbol: str) -> str:
    return f"{symbol} از واچ‌لیست حذف شد."


def alert_text(alert: Any) -> str:
    label = getattr(alert, "label", None) or ALERT_LABELS.get(alert.kind, alert.kind)
    lines = [
        "CHEF AI | ALERT",
        f"Symbol: {alert.symbol}",
        f"Event: {label}",
    ]
    if alert.detail:
        lines.append(f"Detail: {alert.detail}")
    lines.extend(
        (
            "زمان: " + _format_ms(int(time.time() * 1000)),
            "",
            "این هشدار است، نه سیگنال جدید. تصمیم ورود فقط با ستاپ ACTIVE و حجم با /position است.",
        )
    )
    return "\n".join(lines)


def analyst_usage() -> str:
    return (
        "پرسشت را بعد از /ask بنویس؛ نمونه: /ask الان سیگنال داریم؟\n"
        "می‌توانی بدون دستور هم مستقیم بنویسی. /help فهرست کامل است."
    )


def report_usage() -> str:
    return "استفاده: /report daily یا /report weekly"


def analyst_help() -> str:
    return (
        "تحلیل‌گر CHEF AI\n\n"
        "پرسش‌هایی که می‌فهمم:\n"
        "- «الان سیگنال داریم؟» → اسکن بازار و رتبه‌بندی شواهد\n"
        "- «بیت‌کوین رو تحلیل کن» یا «BTCUSDT چطوره؟» → تحلیل از بالا به پایین\n"
        "- «ریسک بیت‌کوین چقدر باشه؟» → حجم پیش‌نمایش از موجودی ثبت‌شده\n"
        "- «خبر چی؟» → اخبار با منبع و زمان\n"
        "- «عملکردت چطور بوده؟» → نتیجه پیپر تریدینگ\n"
        "- «گزارش هفتگی» → آمار ثبت‌شده\n"
        "- «وضعیت بازار» → نمای بازار و آخرین اسکن\n"
        "- «واچ‌لیست» → ارزهای تحت نظر\n\n"
        "دستورها: /ask پرسش | /report daily|weekly | /scan | /watchlist | /signal\n"
        "من فقط از داده واقعی موتورها جواب می‌دهم؛ اگر داده‌ای نبود همان را می‌گویم و نتیجه نمی‌سازم."
    )


# One key per button of the analyst screen; the buttons themselves are built in `ui`.
ANALYST_QUESTIONS: dict[str, str] = {
    "SIGNAL": "الان سیگنال داریم؟",
    "BTC": "بیت کوین رو تحلیل کن",
    "REPORT": "گزارش هفتگی بده",
    "PERF": "عملکردت چطور بوده؟",
}


def analyst_home() -> str:
    return (
        "تحلیل‌گر CHEF AI\n\n"
        "با یک لمس بپرس:\n"
        "دکمه‌های زیر همین پیام پرسش‌های آماده‌اند و هر پاسخ از ابزارهای واقعی می‌آید.\n\n"
        "یا خودت بنویس:\n"
        "هر پیام آزاد به تحلیل‌گر می‌رود؛ مثلاً «ریسک بیت‌کوین چقدر باشه؟» یا «خبر چی؟».\n\n"
        "دستورها:\n"
        "/ask پرسش | /report daily|weekly | /scan | /watchlist | /signal\n\n"
        "من فقط از داده واقعی موتورها جواب می‌دهم؛ اگر داده‌ای نبود همان را می‌گویم و نتیجه نمی‌سازم."
    )


def report_text(
    report: Mapping[str, Any],
    *,
    stats: Mapping[str, Any] | None = None,
    missing: Sequence[str] = (),
) -> str:
    """Only recorded rows: signals issued, paper results and alerts sent."""
    signals = report.get("signals") or {}
    positions = report.get("positions") or {}
    alerts = report.get("alerts") or {}
    lines = [
        f"گزارش {report.get('label', 'روزانه')} CHEF AI",
        (
            f"بازه: {_format_ms(report.get('since_ms'))} تا "
            f"{_format_ms(report.get('at_ms'))}"
        ),
        "",
        "سیگنال‌های صادرشده:",
    ]
    if signals:
        lines.extend(f"- {status}: {count}" for status, count in signals.items())
    else:
        lines.append("- در این بازه سیگنالی ثبت نشده")

    lines.extend(("", "پوزیشن‌های پیپر بسته‌شده:"))
    if positions.get("trades"):
        lines.append(
            f"- {int(positions['trades'])} معامله | برد {int(positions.get('wins', 0))} | "
            f"سود/زیان {float(positions.get('pnl', 0.0)):+,.2f} USDT"
        )
    else:
        lines.append("- معامله بسته‌شده‌ای در این بازه نیست")

    lines.extend(("", "هشدارها:"))
    if alerts:
        lines.extend(
            f"- {ALERT_LABELS.get(kind, kind)}: {count}" for kind, count in alerts.items()
        )
    else:
        lines.append("- هشداری در این بازه ارسال نشده")

    if stats and stats.get("trades"):
        lines.extend(
            (
                "",
                (
                    f"پیپر از ابتدا: {int(stats['trades'])} معامله | "
                    f"برد {float(stats['win_rate']):.1f}٪ | "
                    f"سود/زیان {float(stats['net_pnl']):+,.2f} USDT"
                ),
            )
        )
    if missing:
        lines.extend(("", "داده‌های ناقص:"))
        lines.extend(f"- {item}" for item in missing)
    lines.extend(
        (
            "",
            "این اعداد فقط از رکوردهای ثبت‌شده ساخته شده‌اند؛ هیچ معامله‌ای حذف یا دستکاری نشده است.",
        )
    )
    return "\n".join(lines)


def _decision_line(status: str) -> str:
    if status == ACTIVE:
        return "تصمیم: ستاپ کامل است؛ ورود فقط با حد ضرر همین تحلیل و حجم فاز ۶."
    if status == WAIT:
        return "تصمیم: معامله نکن؛ تا تکمیل تأییدها صبر کن."
    return "تصمیم: معامله نکن (NO TRADE)."


def _analyst_missing(answer: Any) -> str:
    lines = [
        "پاسخ CHEF AI",
        "برای این پرسش داده کافی نداشتم، پس نتیجه‌ای نمی‌سازم.",
    ]
    if answer.missing:
        lines.extend(f"- {item}" for item in answer.missing)
    lines.extend(
        (
            "",
            f"ابزارهای استفاده‌شده: {', '.join(answer.tools_used) or 'هیچ'}",
            f"زمان داده: {_format_ms(answer.at_ms)}",
        )
    )
    return "\n".join(lines)


def _analyst_market(answer: Any, settings: Settings) -> str:
    lines = ["نمای بازار CHEF AI", f"زمان: {_format_ms(answer.at_ms)}"]
    if answer.overview:
        lines.append("")
        lines.extend(
            (
                f"{row.symbol}: {_price(row.mark_price)} | {_pct(row.price_change_pct_24h)} | "
                f"حجم {_volume(row.quote_volume_24h)} | فاندینگ {_funding(row.funding_rate)}"
            )
            for row in answer.overview
        )
    if answer.scan is not None:
        lines.extend(
            (
                "",
                (
                    f"آخرین اسکن: {_format_ms(answer.scan.finished_at_ms)} | "
                    f"بررسی {answer.scan.scanned} نماد | ACTIVE {len(answer.scan.active)} | "
                    f"WAIT {len(answer.scan.waiting)}"
                ),
            )
        )
        for item in answer.scan.opportunities[: settings.scan_top_results]:
            lines.append(
                f"- {item.symbol} {str(item.direction or '—').upper()} | {item.status} | "
                f"R:R خالص {_rr_value(item.net_rr)} | تأییدها {item.confirmations}"
            )
    else:
        lines.extend(("", "اسکنی ثبت نشده؛ /scan را بزن."))

    if answer.missing:
        lines.extend(("", "داده‌های ناقص:"))
        lines.extend(f"- {item}" for item in answer.missing)
    lines.extend(
        (
            "",
            "این نما داده است، نه سیگنال؛ ستاپ و R:R از /signal و /scan می‌آید.",
        )
    )
    return "\n".join(lines)


def _analyst_performance(answer: Any) -> str:
    lines = [performance_text(answer.stats or {})]
    if answer.missing:
        lines.extend(("", "داده‌های ناقص:"))
        lines.extend(f"- {item}" for item in answer.missing)
    return "\n".join(lines)


def _analyst_symbol(answer: Any) -> str:
    evaluation = answer.evaluation
    snapshot = evaluation.snapshot
    picture = evaluation.picture
    decision = evaluation.decision
    candidate = decision.candidate

    lines = [
        f"تحلیل CHEF برای {evaluation.symbol}",
        (
            f"داده: مارک {_price(snapshot.mark_price)} | "
            f"تغییر ۲۴ ساعته {_pct(snapshot.price_change_pct_24h)} | "
            f"زمان {_format_ms(evaluation.at_ms)}"
        ),
        (
            f"جهت تایم‌فریم بالاتر: {DIRECTION_FA.get(picture.bias, 'نامشخص')} "
            f"(منبع: {', '.join(picture.bias_sources) or 'داده کافی نیست'})"
        ),
    ]
    if answer.note:
        lines.append(answer.note)

    if candidate is not None:
        lines.extend(
            (
                "",
                (
                    f"سناریوی {str(candidate.direction).upper()}: ورود "
                    f"{_price(candidate.entry_low)} تا {_price(candidate.entry_high)} | "
                    f"حد ضرر {_price(candidate.stop_loss)} | TP1 {_price(candidate.tp1)} | "
                    f"TP2 {_price(candidate.tp2)}"
                ),
                f"R:R: {_rr(candidate.net_rr)} (ناخالص {candidate.gross_rr:.2f})",
                (
                    "مقایسه LONG و SHORT: سناریوی بررسی‌شده "
                    f"{str(candidate.direction).upper()} است؛ سناریوی مقابل تنها با شکست "
                    "همان سطح ابطال معتبر می‌شود."
                ),
            )
        )
    else:
        lines.extend(("", "سناریو: هیچ ناحیه معتبری برای LONG یا SHORT پیدا نشد."))

    if answer.opposing:
        lines.append(f"سناریوی مخالف: {answer.opposing}")
    if picture.invalidation:
        lines.extend(f"ابطال: {item}" for item in picture.invalidation)

    if answer.contradictions:
        lines.extend(("", "تناقض‌ها:"))
        lines.extend(f"- {item}" for item in answer.contradictions)
    if answer.news_gate:
        lines.extend(("", "هشدار رویداد:"))
        lines.extend(f"- {item}" for item in answer.news_gate)

    lines.extend(("", f"وضعیت: {decision.status}"))
    if decision.reasons:
        lines.extend(f"- {reason}" for reason in decision.reasons)
    lines.append(_decision_line(decision.status))

    if answer.plan is not None:
        plan = answer.plan
        if plan.status == "OK":
            lines.extend(
                (
                    "",
                    "حجم پیش‌نمایش بر اساس ریسک ثبت‌شده شما:",
                    (
                        f"حجم {plan.quantity:g} | ارزش {plan.notional:,.2f} USDT | "
                        f"مارجین {plan.margin:,.2f} | حداکثر ضرر {plan.max_loss:,.2f} USDT"
                    ),
                    "این پیش‌نمایش است و پوزیشنی ثبت نمی‌شود؛ ثبت از /position انجام می‌شود.",
                )
            )
        else:
            lines.extend(("", "حجم محاسبه نشد:"))
            lines.extend(f"- {reason}" for reason in plan.reasons)
    elif answer.limit_reasons:
        lines.extend(("", "حجم و محدودیت‌ها:"))
        lines.extend(f"- {reason}" for reason in answer.limit_reasons)

    if answer.missing:
        lines.extend(("", "داده‌های ناقص:"))
        lines.extend(f"- {item}" for item in answer.missing)
    lines.extend(
        (
            "",
            f"ابزارهای استفاده‌شده: {', '.join(answer.tools_used) or 'هیچ'}",
            (
                "این پاسخ از داده واقعی موتورها ساخته شده است، نه از حافظه مدل زبانی؛ "
                "هیچ سود قطعی یا نرخ برد تضمینی اعلام نمی‌شود."
            ),
            f"زمان داده: {_format_ms(answer.at_ms)}",
        )
    )
    return "\n".join(lines)


def analyst_text(answer: Any, settings: Settings) -> str:
    """One dispatcher over the answer kinds; every number came from a tool call."""
    intent = answer.intent
    if intent == "help":
        return analyst_help()
    if intent == "unknown":
        return analyst_help()
    if intent == "scan":
        return scan_text(answer.scan, settings) if answer.scan is not None else _analyst_missing(answer)
    if intent == "report":
        return report_text(
            answer.report or {}, stats=answer.stats, missing=answer.missing
        )
    if intent == "news":
        if not answer.news and not answer.news_gate:
            return _analyst_missing(answer)
        return news_text(
            answer.news,
            symbol=answer.symbol,
            etf_note=ETF_FLOWS_UNAVAILABLE,
            unlock_note=TOKEN_UNLOCKS_UNAVAILABLE,
        )
    if intent == "performance":
        return _analyst_performance(answer)
    if intent == "market":
        return _analyst_market(answer, settings)
    if intent == "watchlist":
        return watchlist_text(answer.watchlist)
    if answer.evaluation is None:
        return _analyst_missing(answer)
    return _analyst_symbol(answer)



# One frame for every message: the titles, rules and HTML live in `chef.bot.ui`, so a
# new screen cannot come out looking different. `engines` is skipped because it returns
# lines for another screen instead of one message.
_NO_FRAME = {"engines"}


def _framed(build):
    @wraps(build)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        return ui.card(build(*args, **kwargs))

    return wrapper


for _name, _value in tuple(vars().items()):
    if _name.startswith("_") or _name in _NO_FRAME:
        continue
    if not callable(_value) or getattr(_value, "__module__", None) != __name__:
        continue
    globals()[_name] = _framed(_value)
