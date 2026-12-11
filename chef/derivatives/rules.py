"""How open interest, funding and the book read next to price. Rules, not opinions."""

from __future__ import annotations

# A smaller move than this is treated as unchanged, so noise is not called a signal.
FLAT_TOLERANCE_PCT = 0.05


def oi_price_reading(price_change_pct: float | None, oi_change_pct: float | None) -> str:
    """The four classic price/OI combinations, or an explicit «enough data» answer."""
    if price_change_pct is None or oi_change_pct is None:
        return "داده کافی برای مقایسه قیمت و Open Interest نیست"
    price = 0.0 if abs(price_change_pct) < FLAT_TOLERANCE_PCT else price_change_pct
    interest = 0.0 if abs(oi_change_pct) < FLAT_TOLERANCE_PCT else oi_change_pct
    if price == 0 or interest == 0:
        return "تغییر قیمت یا Open Interest معنی‌دار نیست؛ خوانشی از این ترکیب نمی‌دهیم"
    if price < 0 and interest > 0:
        return "کاهش قیمت با افزایش OI: ورود موقعیت‌های جدید فروش"
    if price < 0 and interest < 0:
        return "کاهش قیمت با کاهش OI: بسته شدن موقعیت‌ها یا لیکوییدیشن لانگ‌ها"
    if price > 0 and interest > 0:
        return "افزایش قیمت با افزایش OI: ورود موقعیت‌های جدید خرید"
    return "افزایش قیمت با کاهش OI: بسته شدن شورت‌ها"


def funding_reading(funding_rate: float | None) -> str:
    if funding_rate is None:
        return "فاندینگ در دسترس نیست"
    percent = funding_rate * 100
    if percent > 0.01:
        return f"فاندینگ مثبت و بالا ({percent:+.4f}٪): هزینه نگه‌داشتن لانگ"
    if percent < -0.01:
        return f"فاندینگ منفی و بالا ({percent:+.4f}٪): هزینه نگه‌داشتن شورت"
    return f"فاندینگ متعادل ({percent:+.4f}٪)"


def book_reading(imbalance: float | None, spread_pct: float | None, thin: bool | None) -> str:
    """The order book is a snapshot: it is described, never used as the reason alone."""
    if imbalance is None or spread_pct is None:
        return "دفتر سفارش در دسترس نیست"
    parts: list[str] = []
    if imbalance > 0.1:
        parts.append(f"عمق خرید بیشتر است ({imbalance:+.2f})")
    elif imbalance < -0.1:
        parts.append(f"عمق فروش بیشتر است ({imbalance:+.2f})")
    else:
        parts.append(f"دفتر متعادل است ({imbalance:+.2f})")
    parts.append(f"اسپرد {spread_pct:.4f}٪")
    if thin:
        parts.append("عمق دفتر نازک است و سفارش بزرگ قیمت را جابه‌جا می‌کند")
    parts.append("این عکس لحظه‌ای است، نه مبنای تصمیم")
    return " | ".join(parts)


LIQUIDATION_UNAVAILABLE = (
    "لیکوییدیشن‌ها endpoint عمومی REST ندارند؛ فقط از استریم WebSocket "
    "(!forceOrder@arr) قابل دریافت‌اند و فعلاً در دسترس نیستند"
)
