"""Public, key-less news feeds: RSS/Atom, Binance announcements and GDELT."""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ElementTree  # noqa: N817
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class NewsError(Exception):
    pass


class NewsUnavailable(NewsError):
    pass


class NewsRejected(NewsError):
    pass


@dataclass(frozen=True, slots=True)
class RawItem:
    title: str
    link: str
    published_ms: int


FED_URL = "https://www.federalreserve.gov/feeds/press_all.xml"
CPI_URL = "https://www.bls.gov/feed/cpi.rss"
NFP_URL = "https://www.bls.gov/feed/empsit.rss"
COINDESK_URL = "https://www.coindesk.com/arc/outboundfeeds/rss/"
COINTELEGRAPH_URL = "https://cointelegraph.com/rss"
BINANCE_URL = (
    "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
    "?type=1&catalogId=48&pageNo=1&pageSize=20"
)
GDELT_URL = (
    "https://api.gdeltproject.org/api/v2/doc/doc"
    "?query=(bitcoin%20OR%20crypto)%20(hack%20OR%20sec%20OR%20regulation)"
    "&mode=artlist&format=json&maxrecords=20&sort=datedesc"
)


async def fetch_text(client: httpx.AsyncClient, url: str) -> str:
    try:
        response = await client.get(url)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise NewsUnavailable(f"{url}: {type(exc).__name__}") from exc
    if response.status_code >= 500:
        raise NewsUnavailable(f"{url}: HTTP {response.status_code}")
    if response.status_code >= 400:
        raise NewsRejected(f"{url}: HTTP {response.status_code}")
    return response.text


def parse_feed(text: str) -> list[RawItem]:
    """RSS and Atom items; a malformed document yields an explicit error."""
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise NewsUnavailable(f"feed could not be parsed: {exc}") from exc

    items: list[RawItem] = []
    for element in root.iter():
        tag = element.tag.split("}")[-1]
        if tag not in {"item", "entry"}:
            continue
        title = _child_text(element, "title")
        link = _child_text(element, "link")
        if not link:
            link = _link_href(element)
        published = _child_text(element, "pubDate") or _child_text(element, "updated")
        published_ms = _parse_date(published)
        if title and published_ms is not None:
            items.append(RawItem(title=title, link=link or "", published_ms=published_ms))
    return items


def _child_text(element: ElementTree.Element, name: str) -> str:
    for child in element:
        if child.tag.split("}")[-1] == name and child.text:
            return child.text.strip()
    return ""


def _link_href(element: ElementTree.Element) -> str:
    for child in element:
        if child.tag.split("}")[-1] == "link":
            return child.attrib.get("href", "").strip()
    return ""


def _parse_date(value: str) -> int | None:
    """RFC 5322 (RSS) and ISO 8601 (Atom) dates."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return int(moment.timestamp() * 1000)
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if parsed is None:
        return None
    return int(parsed.timestamp() * 1000)


def parse_binance_announcements(payload: Any) -> list[RawItem]:
    """Listing and delisting announcements from the public CMS endpoint."""
    items: list[RawItem] = []
    try:
        catalogs = payload["data"]["catalogs"]
        articles = catalogs[0]["articles"]
    except (KeyError, IndexError, TypeError):
        return items
    for article in articles:
        try:
            title = str(article["title"]).strip()
            code = str(article["code"])
            released = int(article["releaseDate"])
        except (KeyError, TypeError, ValueError):
            continue
        link = f"https://www.binance.com/en/support/announcement/{code}"
        items.append(RawItem(title=title, link=link, published_ms=released))
    return items


def parse_gdelt(payload: Any) -> list[RawItem]:
    items: list[RawItem] = []
    articles = payload.get("articles") if isinstance(payload, dict) else None
    if not isinstance(articles, list):
        return items
    for article in articles:
        try:
            title = str(article["title"]).strip()
            link = str(article["url"]).strip()
            seen = str(article["seendate"])
        except (KeyError, TypeError):
            continue
        published_ms = _parse_gdelt_date(seen)
        if title and published_ms is not None:
            items.append(RawItem(title=title, link=link, published_ms=published_ms))
    return items


def _parse_gdelt_date(value: str) -> int | None:
    # شکل: 20261212T080000Z
    try:
        clean = value.strip().rstrip("Z")
        moment = datetime.strptime(clean, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    return int(moment.timestamp() * 1000)


async def fetch_json(client: httpx.AsyncClient, url: str) -> Any:
    text = await fetch_text(client, url)
    try:
        return __import__("json").loads(text)
    except ValueError as exc:
        raise NewsUnavailable(f"{url}: response was not JSON") from exc
