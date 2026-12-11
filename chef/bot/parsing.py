"""Turning user input into numbers, including Persian and Arabic digits."""

from __future__ import annotations

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def parse_number(raw: str) -> float | None:
    cleaned = raw.translate(_DIGITS).replace("٪", "").replace("%", "").replace("٬", "").replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None
