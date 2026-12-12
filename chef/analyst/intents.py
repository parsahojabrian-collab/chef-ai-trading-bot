"""What the user is asking, read from their own words. No model, no guessing.

A message that matches nothing is ``UNKNOWN``, and the analyst says so instead of
inventing an answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SIGNAL = "signal"
MARKET = "market"
SYMBOL = "symbol"
RISK = "risk"
NEWS = "news"
PERFORMANCE = "performance"
SCAN = "scan"
REPORT = "report"
WATCHLIST = "watchlist"
HELP = "help"
UNKNOWN = "unknown"

# Only these tickers are recognised, so a random English word is never a symbol.
TICKERS: tuple[str, ...] = (
    "BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LINK", "TON",
    "TRX", "LTC", "BCH", "DOT", "NEAR", "SUI", "APT", "ARB", "OP", "UNI",
)

PERSIAN_NAMES: dict[str, str] = {
    "بیت کوین": "BTCUSDT",
    "بیتکوین": "BTCUSDT",
    "اتریوم": "ETHUSDT",
    "سولانا": "SOLUSDT",
    "ریپل": "XRPUSDT",
    "دوج": "DOGEUSDT",
}

WINDOWS: tuple[tuple[str, str], ...] = (
    ("روزانه", "daily"),
    ("امروز", "daily"),
    ("daily", "daily"),
    ("هفتگی", "weekly"),
    ("این هفته", "weekly"),
    ("weekly", "weekly"),
)

# Order matters: the first family that matches names the question.
KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (REPORT, ("گزارش", "report")),
    (SCAN, ("اسکن", "scan", "فرصت", "بهترین ستاپ")),
    (SIGNAL, ("سیگنال", "ستاپ", "setup", "signal")),
    (RISK, ("ریسک", "حجم", "سایز", "مدیریت سرمایه", "چقدر وارد", "position")),
    (NEWS, ("خبر", "اخبار", "news", "رویداد")),
    (PERFORMANCE, ("عملکرد", "performance", "win rate", "پیپر", "برد")),
    (WATCHLIST, ("واچلیست", "watchlist", "تحت نظر")),
    (MARKET, ("بازار", "market", "وضعیت کلی")),
    (HELP, ("کمک", "help", "چه کاری", "چیکار")),
)

LATIN_TICKER = re.compile(r"\b([A-Z]{2,10}USDT)\b")
LATIN_WORD = re.compile(r"\b([A-Z]{2,10})\b")


def normalise(text: str) -> str:
    """A ZWNJ would split «بیت‌کوین» into a word nobody matches."""
    return (text or "").replace("\u200c", " ").strip().lower()


def symbol_in(text: str) -> str | None:
    lowered = normalise(text)
    for name, symbol in PERSIAN_NAMES.items():
        if name in lowered:
            return symbol
    upper = (text or "").upper()
    explicit = LATIN_TICKER.findall(upper)
    if explicit:
        return explicit[0]
    for token in LATIN_WORD.findall(upper):
        if token in TICKERS:
            return f"{token}USDT"
    return None


@dataclass(frozen=True, slots=True)
class Intent:
    name: str
    symbol: str | None = None
    window: str | None = None


def parse(text: str) -> Intent:
    lowered = normalise(text)
    symbol = symbol_in(text)
    window = next((value for word, value in WINDOWS if word in lowered), None)
    for name, words in KEYWORDS:
        if any(word in lowered for word in words):
            return Intent(name, symbol, window if name == REPORT else None)
    if symbol is not None:
        return Intent(SYMBOL, symbol, window)
    return Intent(UNKNOWN)
