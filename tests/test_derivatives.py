from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import text

from chef.bot.handlers import flow as flow_handlers
from chef.bot.state import AppState, default_setting_values
from chef.constants import STATE_KEY
from chef.db.engine import create_session_factory
from chef.derivatives import rules
from chef.derivatives.models import (
    book_stats,
    change_over,
    cvd_from_klines,
    funding_point,
    open_interest_points,
    taker_flow,
)
from chef.derivatives.service import DerivativesService
from chef.market import BinanceFuturesClient, MarketRejected
from chef.market.service import MarketDataService
from chef.security import RateLimiter
from chef.services.runtime import Runtime

BASE = "https://fapi.binance.test"
NOW = 1_800_000_000_000
HOUR = 3_600_000

OI_HISTORY = [
    {"symbol": "BTCUSDT", "sumOpenInterest": "100", "sumOpenInterestValue": "10000",
     "timestamp": NOW - 4 * HOUR},
    {"symbol": "BTCUSDT", "sumOpenInterest": "110", "sumOpenInterestValue": "11000",
     "timestamp": NOW - HOUR},
    {"symbol": "BTCUSDT", "sumOpenInterest": "120", "sumOpenInterestValue": "12000",
     "timestamp": NOW},
]
FUNDING = [{"symbol": "BTCUSDT", "fundingRate": "0.0001", "fundingTime": NOW - HOUR}]
TAKER = [{"symbol": "BTCUSDT", "buySellRatio": "1.25", "buyVol": "5000", "sellVol": "4000",
          "timestamp": NOW}]
DEPTH = {
    "lastUpdateId": 1,
    "bids": [["100.0", "2"], ["99.9", "1"]],
    "asks": [["100.2", "1.5"], ["100.3", "2"]],
}


def kline(close: str, taker: str) -> list[object]:
    return [NOW - HOUR, "100", "110", "90", close, "10", NOW - HOUR + 1000, "1000", 5, taker, "0", "0"]


KLINES = [kline("100", "6"), kline("100", "6"), kline("100", "6"), kline("100", "6")]


def exchange(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    symbol = request.url.params.get("symbol") or "BTCUSDT"
    if path == "/fapi/v1/time":
        return httpx.Response(200, json={"serverTime": NOW})
    if path == "/futures/data/openInterestHist":
        return httpx.Response(200, json=OI_HISTORY)
    if path == "/fapi/v1/fundingRate":
        return httpx.Response(200, json=FUNDING)
    if path == "/futures/data/takerlongshortRatio":
        return httpx.Response(200, json=TAKER)
    if path == "/fapi/v1/depth":
        return httpx.Response(200, json={**DEPTH, "symbol": symbol})
    if path == "/fapi/v1/klines":
        return httpx.Response(200, json=KLINES)
    if path == "/fapi/v1/premiumIndex":
        return httpx.Response(200, json={"symbol": symbol, "markPrice": "100.1",
                                        "indexPrice": "100.0", "lastFundingRate": "0.0001",
                                        "nextFundingTime": NOW + HOUR})
    if path == "/fapi/v1/openInterest":
        return httpx.Response(200, json={"symbol": symbol, "openInterest": "120"})
    if path == "/fapi/v1/ticker/bookTicker":
        return httpx.Response(200, json={"symbol": symbol, "bidPrice": "100.0", "askPrice": "100.2"})
    if path == "/fapi/v1/ticker/24hr":
        return httpx.Response(200, json={"symbol": symbol, "lastPrice": "100.1",
                                        "priceChangePercent": "-1.10", "quoteVolume": "1000000"})
    return httpx.Response(404, json={"msg": "unknown"})


def build_client(**kwargs) -> BinanceFuturesClient:
    return BinanceFuturesClient(
        base_url=BASE, transport=httpx.MockTransport(exchange), now_ms=lambda: NOW, **kwargs
    )


@pytest.fixture
async def derivatives_service(engine):
    service = DerivativesService(
        client=build_client(), session_factory=create_session_factory(engine), thin_book_usdt=250_000
    )
    yield service


def test_open_interest_history_is_sorted():
    points = open_interest_points(list(reversed(OI_HISTORY)))
    assert [point.value for point in points] == [100.0, 110.0, 120.0]


def test_open_interest_change_needs_a_covered_window():
    points = open_interest_points(OI_HISTORY)
    assert change_over(points, HOUR) == pytest.approx((120 - 110) / 110 * 100)
    assert change_over(points, 4 * HOUR) == pytest.approx(20.0)
    assert change_over(points, 24 * HOUR) is None


def test_funding_and_taker_rows_are_read():
    assert funding_point(FUNDING) == (0.0001, NOW - HOUR)
    assert taker_flow(TAKER) == (1.25, 5000.0, 4000.0)
    assert funding_point([]) is None


def test_cvd_uses_taker_volume_of_closed_candles_only():
    raw = KLINES + [[NOW, "100", "110", "90", "100", "10", NOW + HOUR, "1", 5, "9", "0", "0"]]
    cvd, change, count = cvd_from_klines(raw, now_ms=NOW)
    assert count == 4
    assert cvd == pytest.approx(8.0)  # four candles of 2 * 6 - 10
    assert change == pytest.approx(8.0)


def test_book_depth_imbalance_and_spread():
    bid, ask, imbalance, spread, thin = book_stats(DEPTH, band_pct=0.5, thin_book_usdt=250_000)
    assert bid == pytest.approx(100.0 * 2 + 99.9 * 1)
    assert ask == pytest.approx(100.2 * 1.5 + 100.3 * 2)  # both asks sit inside the band
    assert imbalance == pytest.approx((bid - ask) / (bid + ask))
    assert spread == pytest.approx(0.2 / 100.0 * 100)
    assert thin is True


def test_book_outside_the_band_is_not_counted():
    wide = {"bids": [["100.0", "1"], ["50.0", "100"]], "asks": [["100.1", "1"]]}
    bid, ask, *_ = book_stats(wide, band_pct=0.5, thin_book_usdt=1)
    assert bid == pytest.approx(100.0)
    assert ask == pytest.approx(100.1)


async def test_snapshot_reads_every_source(derivatives_service):
    snapshot = await derivatives_service.snapshot("btc")
    assert snapshot.symbol == "BTCUSDT"
    assert snapshot.open_interest == pytest.approx(120)
    assert snapshot.oi_change_pct["1h"] == pytest.approx((120 - 110) / 110 * 100)
    assert snapshot.funding_rate == pytest.approx(0.0001)
    assert snapshot.taker_buy_sell_ratio == pytest.approx(1.25)
    assert snapshot.cvd == pytest.approx(8.0)
    assert snapshot.book_imbalance is not None
    assert snapshot.thin_book is True


async def test_snapshot_is_stored(derivatives_service, engine):
    await derivatives_service.snapshot("BTCUSDT")
    async with create_session_factory(engine)() as session:
        rows = (await session.execute(text("SELECT COUNT(*) FROM derivatives_snapshots"))).scalar_one()
        points = (await session.execute(text("SELECT COUNT(*) FROM open_interest_points"))).scalar_one()
    assert rows == 1
    assert points == 3


async def test_a_missing_source_is_noted(engine):
    def broken(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/futures/data/openInterestHist":
            return httpx.Response(200, json=[])
        return exchange(request)

    service = DerivativesService(
        client=BinanceFuturesClient(
            base_url=BASE, transport=httpx.MockTransport(broken), now_ms=lambda: NOW
        ),
        session_factory=create_session_factory(engine),
    )
    snapshot = await service.snapshot("BTCUSDT")
    assert snapshot.open_interest is None
    assert any("Open Interest" in note for note in snapshot.notes)


async def test_restricted_location_is_reported(engine):
    service = DerivativesService(
        client=BinanceFuturesClient(
            base_url=BASE,
            transport=httpx.MockTransport(lambda request: httpx.Response(451, json={"msg": "no"})),
            now_ms=lambda: NOW,
        ),
        session_factory=create_session_factory(engine),
    )
    with pytest.raises(MarketRejected):
        await service.snapshot("BTCUSDT")
    assert service.status()["ok"] is False


def test_price_and_open_interest_combinations():
    assert "فروش" in rules.oi_price_reading(-2.0, 3.0)
    assert "لیکوییدیشن" in rules.oi_price_reading(-2.0, -3.0)
    assert "خرید" in rules.oi_price_reading(2.0, 3.0)
    assert "شورت" in rules.oi_price_reading(2.0, -3.0)
    assert "معنی‌دار نیست" in rules.oi_price_reading(0.01, 3.0)
    assert "داده کافی" in rules.oi_price_reading(None, 3.0)


def test_funding_and_book_readings_say_they_are_not_enough():
    assert "لانگ" in rules.funding_reading(0.0005)
    assert "شورت" in rules.funding_reading(-0.0005)
    assert "در دسترس نیست" in rules.book_reading(None, None, None)
    assert "مالی" not in rules.book_reading(0.2, 0.01, True)
    assert "مبنای تصمیم" in rules.book_reading(0.2, 0.01, True)


def test_liquidation_note_is_honest():
    assert "WebSocket" in rules.LIQUIDATION_UNAVAILABLE
    assert "در دسترس نیست" in rules.LIQUIDATION_UNAVAILABLE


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
        application=SimpleNamespace(bot_data={STATE_KEY: state}), args=args or [], user_data={}
    )


@pytest.fixture
async def state(settings, engine):
    client = build_client()
    market = MarketDataService(
        client=client, session_factory=create_session_factory(engine), max_age_seconds=3600
    )
    derivatives = DerivativesService(
        client=client, session_factory=create_session_factory(engine), thin_book_usdt=250_000
    )
    return AppState(
        settings=settings,
        engine=engine,
        session_factory=create_session_factory(engine),
        runtime=Runtime(version="test"),
        limiter=RateLimiter(100),
        setting_defaults=default_setting_values(settings),
        market=market,
        derivatives=derivatives,
    )


async def test_flow_command_reports_every_source(state):
    update, message = make_update()
    await flow_handlers.flow_command(update, make_context(state))
    text = message.sent[0]
    assert "BTCUSDT" in text
    assert "Open Interest" in text
    assert "فاندینگ" in text
    assert "Taker Buy/Sell" in text
    assert "CVD" in text
    assert "دفتر سفارش" in text
    assert "لیکوییدیشن" in text
    assert "نه سیگنال" in text
