from __future__ import annotations

import pytest
from sqlalchemy import text

from chef.bot import texts
from chef.db.engine import create_session_factory
from chef.news import NewsService, classify, feeds, models, store
from chef.signal_engine import ACTIVE, NO_TRADE, WAIT, apply_news, SignalDecision

NOW = 1_800_000_000_000
HOUR = 3_600_000

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>Fed</title>
<item><title>Federal Reserve issues FOMC statement</title>
<link>https://example.test/fomc</link>
<pubDate>Thu, 11 Dec 2026 20:00:00 GMT</pubDate></item>
<item><title>Older press release</title>
<link>https://example.test/old</link>
<pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate></item>
</channel></rss>"""

ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Binance Will List TOKENX</title>
<link href="https://example.test/listing"/>
<updated>2026-12-11T20:00:00Z</updated></entry>
</feed>"""


def item(**overrides) -> models.NewsItem:
    values = {
        "id": store.item_id("fed", "https://example.test/x", "t"),
        "source": "fed",
        "kind": "fed",
        "title": "FOMC statement",
        "link": "https://example.test/x",
        "published_at_ms": NOW,
        "reliability": "بالا",
        "affected": (),
        "effect": "رویداد کلان",
        "relevance": 0.5,
    }
    values.update(overrides)
    return models.NewsItem(**values)


def test_rss_items_are_parsed_with_their_dates():
    parsed = feeds.parse_feed(RSS)
    assert len(parsed) == 2
    assert parsed[0].title.startswith("Federal Reserve")
    assert parsed[0].published_ms > parsed[1].published_ms
    assert parsed[0].published_ms > 0


def test_atom_items_are_parsed():
    parsed = feeds.parse_feed(ATOM)
    assert len(parsed) == 1
    assert parsed[0].link == "https://example.test/listing"


def test_a_broken_feed_is_an_error():
    with pytest.raises(feeds.NewsUnavailable):
        feeds.parse_feed("<rss><channel>")


def test_headlines_are_classified():
    assert classify("Federal Reserve issues FOMC statement") == "fed"
    assert classify("CPI rises 0.3% in November") == "cpi"
    assert classify("Nonfarm payrolls beat expectations") == "nfp"
    assert classify("Binance Will List SOLUSDT") == "listing"
    assert classify("Exchange hacked, funds stolen") == "hack"
    assert classify("A week in review") == "project"


def test_a_routine_bank_notice_is_not_a_macro_event():
    assert (
        classify("Federal Reserve Board issues enforcement actions with former employee")
        == "regulation"
    )
    assert classify("Ledger finds apps affected by private key vulnerability") == "hack"
    assert classify("US lawmaker moves to block CFTC framework") == "regulation"


def test_a_filtered_empty_list_points_at_the_unfiltered_one():
    text = texts.news_text([], symbol="BTCUSDT", etf_note="ناموجود", unlock_note="ناموجود")
    assert "بدون فیلتر" in text


def test_only_known_tickers_are_claimed_as_affected():
    assert models.affected_symbols("Binance will list SOL perpetual") == ("SOLUSDT",)
    assert models.affected_symbols("SEC sues an exchange") == ()


async def test_items_are_stored_once(engine):
    service = NewsService(session_factory=create_session_factory(engine), max_age_hours=72)
    async with create_session_factory(engine)() as session:
        first = await store.upsert_items(session, [item()], fetched_at_ms=NOW)
        second = await store.upsert_items(session, [item()], fetched_at_ms=NOW)
        await session.commit()
        rows = (await session.execute(text("SELECT COUNT(*) FROM news_items"))).scalar_one()
    assert first == 1 and second == 1
    assert rows == 1
    await service.close()


async def test_a_fresh_high_impact_event_blocks(engine):
    service = NewsService(
        session_factory=create_session_factory(engine), event_window_minutes=90
    )
    async with create_session_factory(engine)() as session:
        await store.upsert_items(session, [item()], fetched_at_ms=NOW)
        await session.commit()
    reasons = await service.gate(now_ms=NOW + 10 * 60_000)
    assert reasons and any("تازه منتشر" in reason for reason in reasons)
    assert await service.gate(now_ms=NOW + 3 * HOUR) == []
    await service.close()


async def test_a_dead_feed_is_named_and_never_a_silent_pass(engine, monkeypatch):
    def fail(*args, **kwargs):
        raise feeds.NewsError("HTTP 403")

    monkeypatch.setattr(feeds, "fetch_text", fail)
    monkeypatch.setattr(feeds, "fetch_json", fail)
    service = NewsService(session_factory=create_session_factory(engine))

    reasons, note = await service.check(now_ms=NOW)

    assert reasons == ()
    assert note is not None and "در دسترس نبود" in note and "HTTP 403" in note
    await service.close()


async def test_a_quiet_feed_window_leaves_the_gate_empty(engine, monkeypatch):
    async def empty_feed(*args, **kwargs):
        return '<?xml version="1.0"?><rss version="2.0"><channel><title>Fed</title></channel></rss>'

    async def empty_json(*args, **kwargs):
        return {}

    monkeypatch.setattr(feeds, "fetch_text", empty_feed)
    monkeypatch.setattr(feeds, "fetch_json", empty_json)
    service = NewsService(session_factory=create_session_factory(engine))

    reasons, note = await service.check(now_ms=NOW)

    assert reasons == ()
    assert note is None
    await service.close()


async def test_an_unofficial_event_does_not_block(engine):
    service = NewsService(session_factory=create_session_factory(engine))
    async with create_session_factory(engine)() as session:
        await store.upsert_items(
            session, [item(kind="fed", reliability="پایین")], fetched_at_ms=NOW
        )
        await session.commit()
    assert await service.gate(now_ms=NOW) == []
    await service.close()


def decision(status: str = ACTIVE) -> SignalDecision:
    return SignalDecision(
        symbol="BTCUSDT",
        status=status,
        direction="long",
        candidate=None,
        reasons=(),
        at_ms=NOW,
        risk_pct=0.5,
    )


def test_a_fresh_event_turns_active_into_wait():
    downgraded = apply_news(decision(), ["CPI منتشر شد"])
    assert downgraded.status == WAIT
    assert downgraded.reasons == ("CPI منتشر شد",)


def test_news_never_turns_no_trade_into_active():
    unchanged = apply_news(decision(NO_TRADE), ["CPI منتشر شد"])
    assert unchanged.status == NO_TRADE
    assert unchanged.reasons == ()


def test_news_text_shows_source_time_and_effect():
    row = {
        "published_at_ms": NOW,
        "source": "fed",
        "kind": "fed",
        "title": "FOMC statement",
        "reliability": "بالا",
        "effect": "رویداد کلان",
        "affected": "BTCUSDT",
        "event_at_ms": None,
    }
    text = texts.news_text([row], symbol=None, etf_note="ناموجود", unlock_note="ناموجود")
    assert "fed" in text
    assert "FOMC" in text
    assert "BTCUSDT" in text
    assert "بالا" in text
    assert "زمان وقوع" in text
    assert "دستور خرید یا فروش نیست" in text


def test_only_old_news_says_so():
    text = texts.news_text([], symbol="SOLUSDT", etf_note="ناموجود", unlock_note="ناموجود")
    assert "بازه انتخابی" in text
    assert "SOLUSDT" in text



async def test_a_reclassified_item_is_not_shown_with_its_old_kind(engine):
    service = NewsService(session_factory=create_session_factory(engine))
    async with create_session_factory(engine)() as session:
        await store.upsert_items(
            session, [item(kind="project", effect="خبر پروژه")], fetched_at_ms=NOW
        )
        await store.upsert_items(session, [item(kind="hack", effect="هک")], fetched_at_ms=NOW)
        await session.commit()
        rows = await store.latest(session, since_ms=NOW - HOUR, limit=5)
    assert rows[0]["kind"] == "hack"
    assert rows[0]["effect"] == "هک"
    await service.close()
