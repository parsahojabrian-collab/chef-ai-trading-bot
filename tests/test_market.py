from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import text

from chef.bot import texts
from chef.bot.handlers import market as market_handlers
from chef.bot.state import AppState, default_setting_values
from chef.constants import STATE_KEY, USER_KEY
from chef.db.engine import create_session_factory
from chef.market import BinanceFuturesClient, MarketDataService, MarketRateLimited, MarketRejected
from chef.market.models import Candle
from chef.market.validation import dedupe, find_gaps, is_fresh, usable_candles
from chef.security import RateLimiter
from chef.services.runtime import Runtime
from tests.conftest import TOKEN

BASE = "https://fapi.binance.test"
NOW = 1_800_000_000_000
H4 = 4 * 60 * 60 * 1000

PREMIUM = {"symbol": "BTCUSDT", "markPrice": "120.5", "indexPrice": "120.4",
           "lastFundingRate": "0.0001", "nextFundingTime": NOW + 3_600_000}
TICKER = {"symbol": "BTCUSDT", "lastPrice": "120.5", "priceChangePercent": "2.50",
          "quoteVolume": "1000000", "volume": "8300"}
BOOK = {"symbol": "BTCUSDT", "bidPrice": "120.4", "askPrice": "120.6", "time": NOW}
OPEN_INTEREST = {"symbol": "BTCUSDT", "openInterest": "1000", "time": NOW}
ETH_PREMIUM = {"symbol": "ETHUSDT", "markPrice": "3.5", "indexPrice": "3.4",
               "lastFundingRate": "-0.0002", "nextFundingTime": NOW + 3_600_000}
ETH_TICKER = {"symbol": "ETHUSDT", "lastPrice": "3.5", "priceChangePercent": "-1.00",
              "quoteVolume": "500000", "volume": "140000"}
EXCHANGE_INFO = {
    "symbols": [
        {"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT", "contractType": "PERPETUAL",
         "status": "TRADING", "pricePrecision": 2, "quantityPrecision": 3,
         "filters": [
             {"filterType": "PRICE_FILTER", "tickSize": "0.10"},
             {"filterType": "LOT_SIZE", "stepSize": "0.001"},
             {"filterType": "MIN_NOTIONAL", "notional": "5"},
         ]},
    ]
}


def kline(open_time_ms: int, close_time_ms: int, close: str) -> list[object]:
    return [open_time_ms, "100", "130", "90", close, "10", close_time_ms, "1000", 5, "5", "500", "0"]


CANDLES = [
    kline(NOW - 4 * H4, NOW - 3 * H4 - 1, "105"),
    kline(NOW - 3 * H4, NOW - 2 * H4 - 1, "110"),
    kline(NOW - 2 * H4, NOW - H4 - 1, "115"),
    kline(NOW - H4, NOW + 5_000, "120"),  # still forming
]


def _json(payload: object) -> httpx.Response:
    return httpx.Response(200, json=payload, headers={"x-mbx-used-weight-1m": "1"})


def exchange(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    symbol = request.url.params.get("symbol")
    if path == "/fapi/v1/time":
        return _json({"serverTime": NOW})
    if path == "/fapi/v1/premiumIndex":
        if symbol:
            payload = dict(PREMIUM if symbol == "BTCUSDT" else ETH_PREMIUM)
            payload["symbol"] = symbol
            return _json(payload)
        return _json([PREMIUM, ETH_PREMIUM])
    if path == "/fapi/v1/ticker/24hr":
        return _json({**TICKER, "symbol": symbol}) if symbol else _json([TICKER, ETH_TICKER])
    if path == "/fapi/v1/openInterest":
        return _json({**OPEN_INTEREST, "symbol": symbol or "BTCUSDT"})
    if path == "/fapi/v1/ticker/bookTicker":
        return _json({**BOOK, "symbol": symbol or "BTCUSDT"})
    if path == "/fapi/v1/klines":
        return _json(CANDLES)
    if path == "/fapi/v1/exchangeInfo":
        return _json(EXCHANGE_INFO)
    return httpx.Response(404, json={"msg": "unknown endpoint"})


def build_client(**kwargs) -> BinanceFuturesClient:
    return BinanceFuturesClient(
        base_url=BASE,
        transport=httpx.MockTransport(exchange),
        now_ms=lambda: NOW,
        **kwargs,
    )


@pytest.fixture
async def market_service(engine):
    service = MarketDataService(
        client=build_client(),
        session_factory=create_session_factory(engine),
        max_age_seconds=3600,
    )
    yield service
    await service.close()


class FakeUser:
    def __init__(self, telegram_id: int = 42) -> None:
        self.id = telegram_id
        self.username = f"user{telegram_id}"
        self.first_name = "Tester"


class FakeMessage:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def reply_text(self, text: str, **kwargs) -> None:
        self.sent.append(text)


def make_update():
    message = FakeMessage()
    return SimpleNamespace(effective_user=FakeUser(), effective_message=message), message


def make_context(state: AppState, args: list[str] | None = None):
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={STATE_KEY: state}), args=args or [], user_data={USER_KEY: "u1"}
    )


@pytest.fixture
def state(settings, engine, market_service) -> AppState:
    return AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(100),
        setting_defaults=default_setting_values(settings),
        market=market_service,
    )


async def test_snapshot_uses_the_exchange_values(market_service):
    snapshot = await market_service.snapshot("btc")
    assert snapshot.symbol == "BTCUSDT"
    assert snapshot.mark_price == pytest.approx(120.5)
    assert snapshot.funding_rate == pytest.approx(0.0001)
    assert snapshot.open_interest == pytest.approx(1000)
    assert snapshot.spread_pct == pytest.approx((120.6 - 120.4) / 120.4 * 100)


async def test_snapshot_is_stored_with_its_fetch_time(market_service, engine):
    await market_service.snapshot("BTCUSDT")
    async with create_session_factory(engine)() as session:
        row = (
            await session.execute(
                text("SELECT symbol, mark_price, fetched_at_ms FROM market_snapshots")
            )
        ).mappings().one()
    assert row["symbol"] == "BTCUSDT"
    assert row["fetched_at_ms"] == NOW


async def test_forming_candle_is_never_returned(market_service):
    candles = await market_service.candles("BTCUSDT", "4h", limit=4)
    assert len(candles) == 3
    assert all(candle.closed for candle in candles)
    assert candles[-1].close_time_ms == NOW - H4 - 1


async def test_all_fetched_candles_are_stored(market_service, engine):
    await market_service.candles("BTCUSDT", "4h", limit=4)
    async with create_session_factory(engine)() as session:
        stored = (await session.execute(text("SELECT COUNT(*) FROM market_candles"))).scalar_one()
    assert stored == 4


async def test_unknown_interval_is_rejected(market_service):
    with pytest.raises(MarketRejected):
        await market_service.candles("BTCUSDT", "3h")


async def test_symbol_info_reads_the_filters(market_service):
    info = await market_service.symbol_info("BTCUSDT")
    assert info.tick_size == pytest.approx(0.10)
    assert info.step_size == pytest.approx(0.001)
    assert info.min_notional == pytest.approx(5)


async def test_overview_is_sorted_by_quote_volume(market_service):
    rows = await market_service.overview(limit=2)
    assert [row.symbol for row in rows] == ["BTCUSDT", "ETHUSDT"]
    assert rows[0].quote_volume_24h == pytest.approx(1_000_000)


async def test_restricted_location_is_reported_not_guessed(engine):
    client = BinanceFuturesClient(
        base_url=BASE,
        transport=httpx.MockTransport(lambda request: httpx.Response(451, json={"msg": "restricted"})),
        now_ms=lambda: NOW,
    )
    service = MarketDataService(
        client=client, session_factory=create_session_factory(engine), max_age_seconds=3600
    )
    with pytest.raises(MarketRejected):
        await service.snapshot("BTCUSDT")
    status = service.status()
    assert status["ok"] is False
    assert "451" in status["last_error"]
    await service.close()


async def test_client_waits_after_a_rate_limit():
    sleeps: list[float] = []
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "2"})
        return httpx.Response(200, json={"ok": True}, headers={"x-mbx-used-weight-1m": "5"})

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client = BinanceFuturesClient(
        base_url=BASE, transport=httpx.MockTransport(handler), sleep=sleep, now_ms=lambda: NOW
    )
    assert await client.get("/fapi/v1/ping") == {"ok": True}
    assert sleeps == [2.0]
    assert client.used_weight_1m == 5
    await client.close()


async def test_client_refuses_to_spend_more_weight():
    client = BinanceFuturesClient(
        base_url=BASE,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={}, headers={"x-mbx-used-weight-1m": "1200"})
        ),
        max_weight_1m=1200,
        now_ms=lambda: NOW,
    )
    await client.get("/fapi/v1/ping")
    with pytest.raises(MarketRateLimited):
        await client.get("/fapi/v1/time")
    await client.close()


def test_dedupe_keeps_the_newest_row():
    older = Candle("BTCUSDT", "4h", 0, 10, 1, 1, 1, 1, 1, None, None, True, 0)
    newer = Candle("BTCUSDT", "4h", 0, 10, 2, 2, 2, 2, 2, None, None, True, 0)
    assert dedupe([older, newer]) == [newer]


def test_gaps_are_found_between_candles():
    first = Candle("BTCUSDT", "4h", 0, H4 - 1, 1, 1, 1, 1, 1, None, None, True, 0)
    second = Candle("BTCUSDT", "4h", 2 * H4, 3 * H4 - 1, 1, 1, 1, 1, 1, None, None, True, 0)
    assert find_gaps([first, second], H4) == [(H4 - 1, 2 * H4)]


def test_forming_candle_is_unusable():
    closed = Candle("BTCUSDT", "4h", 0, H4 - 1, 1, 1, 1, 1, 1, None, None, True, 0)
    forming = Candle("BTCUSDT", "4h", H4, 2 * H4, 1, 1, 1, 1, 1, None, None, False, 0)
    assert usable_candles([closed, forming], now_ms=2 * H4) == [closed]


def test_freshness_window():
    assert is_fresh(NOW - 30_000, now_ms=NOW, max_age_ms=60_000)
    assert not is_fresh(NOW - 90_000, now_ms=NOW, max_age_ms=60_000)


async def test_btc_command_shows_values_and_timestamp(state):
    update, message = make_update()
    await market_handlers.btc_command(update, make_context(state))
    text = message.sent[0]
    assert "BTCUSDT" in text
    assert "120.5" in text
    assert "زمان دریافت" in text
    assert "نه سیگنال" in text


async def test_btc_command_says_when_data_is_unavailable(settings, engine):
    client = BinanceFuturesClient(
        base_url=BASE,
        transport=httpx.MockTransport(lambda request: httpx.Response(451, json={"msg": "restricted"})),
        now_ms=lambda: NOW,
    )
    service = MarketDataService(
        client=client, session_factory=create_session_factory(engine), max_age_seconds=3600
    )
    state = AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(100),
        setting_defaults=default_setting_values(settings),
        market=service,
    )
    update, message = make_update()
    await market_handlers.btc_command(update, make_context(state))
    assert "در دسترس نیست" in message.sent[0]
    assert "451" in message.sent[0]
    await service.close()


async def test_market_command_lists_symbols(state):
    update, message = make_update()
    await market_handlers.market_command(update, make_context(state))
    text = message.sent[0]
    assert "BTCUSDT" in text
    assert "حجم" in text


async def test_analyze_needs_a_symbol(state):
    from chef.bot.handlers import analysis as analysis_handlers

    update, message = make_update()
    await analysis_handlers.analyze_command(update, make_context(state))
    assert "/analyze BTCUSDT" in message.sent[0]


async def test_analyze_includes_exchange_data_and_structure(state):
    from chef.bot.handlers import analysis as analysis_handlers

    update, message = make_update()
    await analysis_handlers.analyze_command(update, make_context(state, args=["btc"]))
    text = message.sent[0]
    assert "BTCUSDT" in text
    assert "گام حجم" in text
    assert "کندل‌های ۴ ساعته" in text
    assert "تحلیل تکنیکال و ساختار" in text
    assert "نه سیگنال" in text


async def test_status_marks_the_market_engine_active(state):
    from chef.bot.handlers import core

    await state.market.snapshot("BTCUSDT")
    update, message = make_update()
    await core.status_command(update, make_context(state))
    assert "فاز ۲ — فعال" in message.sent[0]


async def test_unavailable_text_promises_nothing():
    text = texts.market_unavailable("HTTP 451")
    assert "در دسترس نیست" in text
    assert "HTTP 451" in text
    assert "حدسی" in text



async def test_status_does_not_call_a_missing_run_an_error(state):
    from chef.bot.handlers import core

    update, message = make_update()
    await core.status_command(update, make_context(state))
    text = message.sent[0]
    assert "فاز ۲ — بدون اجرا" in text
    assert "خطا: نامشخص" not in text
