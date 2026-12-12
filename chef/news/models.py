"""News items, their kind, their affected symbols and their honest unknowns."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Only these tickers are claimed as affected; a random word is never a symbol.
KNOWN_TICKERS = (
    "BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LINK", "TON",
    "TRX", "LTC", "BCH", "DOT", "NEAR", "SUI", "APT", "ARB", "OP", "UNI",
)
SYMBOL_PATTERN = re.compile(r"\b([A-Z]{2,10})\b")
STOP_WORDS = {
    "SEC", "CEO", "FED", "CPI", "PCE", "NFP", "ETF", "API", "USDT", "USD",
    "IPO", "AI", "USA", "EU", "UK", "AML", "KYC", "DAO", "NFT", "DEX", "CEX",
    "POS", "POW", "L1", "L2", "ATH", "ATL", "FUD", "TVL", "K", "USD",
}

KIND_LABELS: dict[str, str] = {
    "fed": "Fed و نرخ بهره",
    "cpi": "CPI",
    "pce": "PCE",
    "nfp": "NFP و اشتغال",
    "listing": "Listing",
    "delisting": "Delisting",
    "hack": "هک یا اکسپلویت",
    "regulation": "قانونی و نظارتی",
    "geopolitics": "ژئوپلیتیک",
    "etf": "ETF Flows",
    "token_unlock": "Token Unlock",
    "project": "خبر پروژه",
}

HIGH_IMPACT = {"fed", "cpi", "pce", "nfp"}

# Order matters: the first matching pattern names the item.
KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fed", ("fomc", "federal funds", "federal open market", "rate decision", "rate cut", "rate hike", "monetary policy", "powell")),
    ("cpi", ("cpi", "consumer price")),
    ("pce", ("pce", "personal consumption")),
    ("nfp", ("nonfarm", "non-farm", "payrolls", "employment situation", "jobless")),
    ("delisting", ("delist", "will remove", "cease trading", "trading suspension")),
    ("listing", ("will list", "will add", "listing", "new perpetual", "launchpool")),
    ("hack", ("hack", "exploit", "breach", "stolen", "drained", "vulnerability", "private key")),
    (
        "regulation",
        (
            "sec ",
            "lawsuit",
            "regulat",
            "approval",
            "court",
            "settlement",
            "enforcement",
            "cftc",
            "lawmaker",
            "congress",
            "legislation",
            "senate",
        ),
    ),
    ("etf", ("etf", "inflow", "outflow", "net flows")),
    ("token_unlock", ("unlock", "vesting", "cliff")),
    ("geopolitics", ("war", "sanction", "tariff", "conflict", "election", "missile")),
)

EFFECTS: dict[str, str] = {
    "fed": "رویداد کلان؛ نوسان بالا و مسیر نامشخص — تا پس از انتشار معامله نکن",
    "cpi": "رویداد کلان؛ نوسان بالا و مسیر نامشخص — تا پس از انتشار معامله نکن",
    "pce": "رویداد کلان؛ نوسان بالا و مسیر نامشخص — تا پس از انتشار معامله نکن",
    "nfp": "رویداد کلان؛ نوسان بالا و مسیر نامشخص — تا پس از انتشار معامله نکن",
    "listing": "معمولاً فشار تقاضا برای همان ارز؛ نقدینگی و اسپرد باید بررسی شود",
    "delisting": "خطر نقدشوندگی و اسپرد برای همان ارز",
    "hack": "ریسک نزولی کوتاه‌مدت و افزایش نوسان؛ اعتبار و منبع خبر تعیین‌کننده است",
    "regulation": "اثر دو طرفه و نامشخص؛ فقط با منبع رسمی معتبر",
    "geopolitics": "اثر کلی بر ریسک بازار؛ جهت قابل پیش‌بینی نیست",
    "etf": "جریان ETF فقط با داده رسمی معنا دارد؛ منبع رایگان در دسترس نیست",
    "token_unlock": "فشار عرضه احتمالی؛ داده قفل توکن منبع رایگان ندارد",
    "project": "خبر پروژه؛ بدون تأیید منابع دیگر مبنای معامله نیست",
}

ETF_FLOWS_UNAVAILABLE = "داده جریان ETF از منبع رایگان و رسمی در دسترس نیست"
TOKEN_UNLOCKS_UNAVAILABLE = "داده تقویم Token Unlock از منبع رایگان و رسمی در دسترس نیست"


@dataclass(frozen=True, slots=True)
class NewsItem:
    id: str
    source: str
    kind: str
    title: str
    link: str
    published_at_ms: int
    reliability: str
    affected: tuple[str, ...]
    effect: str
    event_at_ms: int | None = None
    relevance: float = 0.5


def classify(title: str) -> str:
    lowered = title.lower()
    for kind, words in KEYWORDS:
        if any(word in lowered for word in words):
            return kind
    return "project"


def affected_symbols(title: str) -> tuple[str, ...]:
    found = {
        f"{token}USDT"
        for token in SYMBOL_PATTERN.findall(title.upper())
        if token in KNOWN_TICKERS and token not in STOP_WORDS
    }
    return tuple(sorted(found))
