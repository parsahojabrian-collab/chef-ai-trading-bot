from __future__ import annotations

import pytest

from chef.analysis import indicators, structure
from chef.analysis.engine import (
    TechnicalEngine,
    TimeframeView,
    _confirmations,
    _zones,
    build_picture,
)
from chef.analysis.structure import Swing
from chef.market.models import Candle

STEP = 3_600_000


def make_candles(prices: list[float], *, spread: float = 0.5, interval: str = "1h") -> list[Candle]:
    return [
        Candle(
            "BTCUSDT",
            interval,
            index * STEP,
            (index + 1) * STEP - 1,
            price,
            price + spread,
            price - spread,
            price,
            10.0,
            100.0,
            2,
            True,
            0,
        )
        for index, price in enumerate(prices)
    ]


def rising(count: int = 60, start: float = 100.0, step: float = 0.5) -> list[float]:
    return [start + index * step for index in range(count)]


def view(
    *, direction: str, state: str, rsi: float = 60.0, macd: float = 0.01, vwap: float = 100.0
) -> TimeframeView:
    return TimeframeView(
        interval="1h",
        role="structure",
        direction=direction,
        structure=state,
        last_event=None,
        rsi=rsi,
        macd=macd,
        atr=1.0,
        vwap=vwap,
        fisher=1.0,
        trigger=0.9,
        candles=60,
    )


def test_ema_of_a_flat_series_is_the_same_number():
    values = indicators.ema([5.0] * 30, 10)
    assert values[8] is None
    assert values[-1] == pytest.approx(5.0)


def test_rsi_of_a_pure_uptrend_is_one_hundred():
    assert indicators.rsi(rising(40, 100.0, 1.0))[-1] == pytest.approx(100.0)


def test_rsi_of_a_pure_downtrend_is_zero():
    closes = [100.0 - index for index in range(40)]
    assert indicators.rsi(closes)[-1] == pytest.approx(0.0)


def test_atr_of_equal_range_candles_is_the_range():
    candles = make_candles([100.0] * 30, spread=1.0)
    assert indicators.atr(candles)[-1] == pytest.approx(2.0)


def test_vwap_of_a_flat_market_is_the_price():
    candles = make_candles([100.0] * 10, spread=1.0)
    assert indicators.vwap(candles)[-1] == pytest.approx(100.0)


def test_fisher_is_positive_in_an_uptrend_and_its_trigger_lags():
    values, triggers = indicators.fisher(rising(40, 100.0, 1.0))
    assert values[-1] is not None and float(values[-1]) > 0
    assert triggers[-1] == values[-2]


def test_macd_stays_aligned_with_the_closes():
    closes = rising(60, 100.0, 1.0)
    line, signal, histogram = indicators.macd(closes)
    assert len(line) == len(signal) == len(histogram) == len(closes)
    assert line[-1] is not None and float(line[-1]) > 0
    assert signal[-1] is not None


def test_swings_find_the_peak_and_the_trough():
    prices = [100, 101, 102, 112, 102, 101, 100, 99, 98, 88, 98, 99, 100, 101, 102]
    points = structure.swings(make_candles([float(price) for price in prices]))
    kinds = {(point.kind, point.index) for point in points}
    assert ("high", 3) in kinds
    assert ("low", 9) in kinds


def test_labels_name_higher_and_lower_swings():
    points = [
        Swing(0, 100.0, "high", 0),
        Swing(4, 110.0, "high", 4),
        Swing(8, 105.0, "high", 8),
        Swing(2, 90.0, "low", 2),
        Swing(6, 95.0, "low", 6),
    ]
    named = {point.index: name for point, name in structure.labels(points)}
    assert named == {4: "HH", 8: "LH", 6: "HL"}


def test_structure_state_needs_two_labels_of_the_same_direction():
    points = [
        Swing(0, 100.0, "high", 0),
        Swing(4, 110.0, "high", 4),
        Swing(2, 90.0, "low", 2),
        Swing(6, 95.0, "low", 6),
    ]
    assert structure.structure_state(points) == "up"
    assert structure.structure_state([Swing(0, 100.0, "high", 0)]) == "unknown"


def test_a_close_beyond_a_swing_is_a_bos():
    candles = make_candles([100.0, 104.0, 111.0, 115.0])
    found = structure.events(candles, [Swing(1, 110.0, "high", STEP)])
    assert found and found[0].kind == "BOS" and found[0].direction == "up"


def test_a_flip_after_a_downtrend_is_a_choch():
    candles = make_candles([100.0, 99.0, 98.0, 100.0, 111.0])
    points = [
        Swing(0, 100.5, "low", 0),
        Swing(1, 99.5, "low", STEP),
        Swing(2, 98.5, "low", 2 * STEP),
        Swing(3, 110.0, "high", 3 * STEP),
    ]
    found = structure.events(candles, points)
    assert any(event.kind == "CHoCH" and event.direction == "up" for event in found)


def test_equal_highs_form_one_pool():
    points = [Swing(0, 100.0, "high", 0), Swing(4, 100.1, "high", 4)]
    assert structure.equal_levels(points, tolerance=0.5) == [(100.0, 100.1, "high")]


def test_a_wick_beyond_a_high_that_closes_back_is_a_sweep():
    candles = [
        Candle("BTCUSDT", "1h", 0, STEP - 1, 100.0, 101.0, 99.0, 100.0, 10, 100, 2, True, 0),
        Candle("BTCUSDT", "1h", STEP, 2 * STEP - 1, 100.0, 111.0, 99.0, 100.0, 10, 100, 2, True, 0),
    ]
    found = structure.sweeps(candles, [Swing(0, 105.0, "high", 0)])
    assert found and found[0]["direction"] == "up"


def test_a_gap_between_candles_is_an_fvg():
    candles = [
        Candle("BTCUSDT", "1h", 0, STEP - 1, 100, 101, 99, 100, 10, 100, 2, True, 0),
        Candle("BTCUSDT", "1h", STEP, 2 * STEP - 1, 103, 104, 102, 103, 10, 100, 2, True, 0),
        Candle("BTCUSDT", "1h", 2 * STEP, 3 * STEP - 1, 105, 106, 104, 105, 10, 100, 2, True, 0),
    ]
    zones = structure.imbalances(candles)
    assert zones and zones[0].kind == "fvg-bull"
    assert zones[0].low == pytest.approx(101)
    assert zones[0].high == pytest.approx(104)


def test_a_level_touched_twice_becomes_support():
    points = [
        Swing(0, 100.0, "low", 0),
        Swing(4, 100.1, "low", 4),
        Swing(8, 130.0, "high", 8),
    ]
    clusters = structure.level_clusters(points, tolerance=0.5)
    assert clusters and clusters[0]["touches"] == 2
    assert clusters[0]["kind"] == "low"


def test_an_order_block_is_the_last_opposite_candle():
    candles = make_candles([100.0, 99.0, 101.0, 112.0])
    candles[1] = Candle("BTCUSDT", "1h", STEP, 2 * STEP - 1, 100.0, 100.2, 98.5, 99.0, 10, 100, 2, True, 0)
    events = [structure.Event("BOS", "up", 3, 110.0, 3 * STEP)]
    zones = structure.order_blocks(candles, events)
    assert zones and zones[0].kind == "ob-bull"
    assert zones[0].low == pytest.approx(98.5)


def test_a_close_inside_the_old_range_is_a_fakeout():
    candles = [
        Candle("BTCUSDT", "1h", 0, STEP - 1, 100, 101, 99, 100, 10, 100, 2, True, 0),
        Candle("BTCUSDT", "1h", STEP, 2 * STEP - 1, 100, 111, 99, 100, 10, 100, 2, True, 0),
    ]
    found = structure.breakouts(candles, [Swing(0, 105.0, "high", 0)])
    assert found and found[0]["kind"] == "fakeout"


def test_picture_bias_is_up_when_both_high_timeframes_rise():
    candles = {
        interval: make_candles(rising(60), interval=interval)
        for interval in ("1d", "4h", "1h", "15m", "5m")
    }
    picture = build_picture("BTCUSDT", candles, at_ms=1_000)
    assert picture.bias == "up"
    assert picture.views["1h"].direction == "up"
    assert picture.bias_sources == ("1d", "4h")


def test_confirmations_count_each_family_once():
    candles = {
        interval: make_candles(rising(60), interval=interval)
        for interval in ("1d", "4h", "1h", "15m", "5m")
    }
    picture = build_picture("BTCUSDT", candles, at_ms=1_000)
    assert set(picture.confirmations) <= {"ساختار", "مومنتوم", "حجم و VWAP"}
    assert "مومنتوم" in picture.confirmations


def test_momentum_needs_rsi_and_macd_agreeing():
    confirmations, _ = _confirmations({"1h": view(direction="up", state="up", rsi=40.0)}, "up")
    assert "مومنتوم" not in confirmations
    confirmations, _ = _confirmations({"1h": view(direction="up", state="up", rsi=60.0)}, "up")
    assert "مومنتوم" in confirmations


def test_a_conflicting_timeframe_is_reported():
    _, conflicts = _confirmations({"1h": view(direction="down", state="down")}, "up")
    assert any("مخالف" in item for item in conflicts)


def test_a_thin_timeframe_is_reported_not_computed():
    picture = build_picture("BTCUSDT", {"1h": make_candles([100.0] * 5)}, at_ms=1_000)
    assert picture.views == {}
    assert any("کندل بسته کافی نیست" in note for note in picture.notes)


def test_engine_status_is_honest_until_it_runs():
    engine = TechnicalEngine()
    assert engine.status()["ok"] is False
    engine.build("BTCUSDT", {"1h": make_candles(rising(60))}, at_ms=5)
    status = engine.status()
    assert status["ok"] is True
    assert status["last_at_ms"] == 5



def test_levels_are_placed_against_the_current_price(monkeypatch):
    monkeypatch.setattr("chef.analysis.engine.MIN_CANDLES", 5)
    path = [100.0, 110.0, 100.0, 95.0, 105.0, 110.1, 95.05, 105.0, 100.0]
    zones = _zones({"1h": make_candles(path)}, 100.0, strength=1)
    supports = [zone for zone in zones if zone.kind == "support"]
    resistances = [zone for zone in zones if zone.kind == "resistance"]
    assert supports and all(zone.high < 100.0 for zone in supports)
    assert resistances and all(zone.low > 100.0 for zone in resistances)


def test_a_cluster_is_reported_once(monkeypatch):
    monkeypatch.setattr("chef.analysis.engine.MIN_CANDLES", 5)
    path = [100.0, 110.0, 100.0, 110.02, 100.0, 110.01, 100.0]
    zones = _zones({"1h": make_candles(path)}, 100.0, strength=1)
    resistances = [zone for zone in zones if zone.kind == "resistance"]
    assert len(resistances) == 1



def test_the_given_price_decides_the_side_of_a_level(monkeypatch):
    monkeypatch.setattr("chef.analysis.engine.MIN_CANDLES", 5)
    candles = {"1h": make_candles([100.0, 110.0, 100.0, 110.02, 100.0, 110.01, 100.0])}
    under = build_picture("BTCUSDT", candles, at_ms=0, price=50.0)
    assert any(zone.kind == "resistance" and zone.low > 100 for zone in under.zones)
    above = build_picture("BTCUSDT", candles, at_ms=0, price=200.0)
    assert any(zone.kind == "support" and zone.low > 100 for zone in above.zones)
