"""One evaluation path for /signal, the scanner and the analyst.

The order is the same everywhere: snapshot, closed candles, the technical picture,
derivatives, then the deterministic decision. A derivatives failure is reported in
``flow_error``; a caller that cannot continue without it re-raises instead.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from chef.analysis import Picture, TechnicalEngine
from chef.derivatives import DerivativesService, DerivativesSnapshot
from chef.market import MarketDataService, MarketError, MarketSnapshot
from chef.market.models import Candle
from chef.signal_engine.engine import (
    MIN_NET_RR,
    SLIPPAGE_RATE,
    TAKER_FEE_RATE,
    SignalDecision,
    SignalEngine,
)

INTERVALS: tuple[str, ...] = ("1d", "4h", "1h", "15m", "5m")
CANDLE_LIMIT = 200


@dataclass(frozen=True, slots=True)
class Evaluation:
    symbol: str
    snapshot: MarketSnapshot
    candles: Mapping[str, Sequence[Candle]]
    picture: Picture
    flow: DerivativesSnapshot | None
    decision: SignalDecision
    flow_error: str | None = None

    @property
    def at_ms(self) -> int:
        return self.snapshot.fetched_at_ms


async def evaluate_symbol(
    *,
    market: MarketDataService,
    analysis: TechnicalEngine,
    derivatives: DerivativesService,
    signals: SignalEngine,
    symbol: str,
    risk_pct: float = 0.5,
    min_net_rr: float = MIN_NET_RR,
    fee_rate: float = TAKER_FEE_RATE,
    slippage_rate: float = SLIPPAGE_RATE,
    candles_limit: int = CANDLE_LIMIT,
    tolerate_flow_error: bool = False,
) -> Evaluation:
    """Fetch, analyse, then decide. Every market failure is the caller's to answer."""
    snapshot = await market.snapshot(symbol)
    candles = {
        interval: await market.candles(snapshot.symbol, interval, limit=candles_limit)
        for interval in INTERVALS
    }
    picture = analysis.build(
        snapshot.symbol, candles, at_ms=snapshot.fetched_at_ms, price=snapshot.mark_price
    )

    flow: DerivativesSnapshot | None = None
    flow_error: str | None = None
    try:
        flow = await derivatives.snapshot(snapshot.symbol)
    except MarketError as exc:
        flow_error = str(exc)
        if not tolerate_flow_error:
            raise

    decision = signals.evaluate(
        symbol=snapshot.symbol,
        picture=picture,
        flow=flow,
        candles_by_interval=candles,
        price=snapshot.mark_price,
        at_ms=snapshot.fetched_at_ms,
        risk_pct=risk_pct,
        min_net_rr=min_net_rr,
        fee_rate=fee_rate,
        slippage_rate=slippage_rate,
    )
    return Evaluation(
        symbol=snapshot.symbol,
        snapshot=snapshot,
        candles=candles,
        picture=picture,
        flow=flow,
        decision=decision,
        flow_error=flow_error,
    )
