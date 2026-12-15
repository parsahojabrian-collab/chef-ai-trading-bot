"""Scan the USD-M market: filter it, evaluate each symbol, order what is left.

Nothing here is a probability. The score orders how strong the evidence is, so the
first line of a scan report is the setup with the most independent confirmations,
not the one most likely to win.
"""

from __future__ import annotations

import logging
import time

from chef.analysis import TechnicalEngine
from chef.derivatives import DerivativesService
from chef.market import MarketDataService, MarketError, MarketSnapshot
from chef.scanner.models import SCAN_REJECTED, Opportunity, ScanSummary
from chef.signal_engine import (
    ACTIVE,
    SLIPPAGE_RATE,
    TAKER_FEE_RATE,
    NO_TRADE,
    WAIT,
    Evaluation,
    SignalEngine,
    evaluate_symbol,
)

logger = logging.getLogger(__name__)


def rank_opportunity(
    *, status: str, confirmations: int, net_rr: float | None, distance_atr: float | None
) -> float:
    """Evidence quality only: families, status, solvency and how far the entry is."""
    score = 2.0 * confirmations
    score += 1.0 if status == ACTIVE else 0.5 if status == WAIT else 0.0
    score += min(net_rr or 0.0, 4.0) / 2.0
    score -= min(distance_atr or 0.0, 2.0) * 0.25
    return round(score, 2)


def distance_atr(spec: Evaluation) -> float | None:
    """How far the price is from the entry, in ATR of the setup timeframe."""
    atr = None
    for interval in ("1h", "15m", "4h"):
        view = spec.picture.views.get(interval)
        if view is not None and view.atr:
            atr = view.atr
            break
    candidate = spec.decision.candidate
    if atr is None or atr <= 0 or candidate is None:
        return None
    return abs(spec.snapshot.mark_price - candidate.entry_ref) / atr


class MarketScanner:
    """Reads the market through the phase-2 and phase-4 services, never a cache."""

    def __init__(
        self,
        *,
        market: MarketDataService,
        derivatives: DerivativesService,
        analysis: TechnicalEngine,
        signals: SignalEngine,
        risk_pct: float = 0.5,
        min_net_rr: float = 2.0,
        min_quote_volume: float = 50_000_000.0,
        max_spread_pct: float = 0.1,
        fee_rate: float = TAKER_FEE_RATE,
        slippage_rate: float = SLIPPAGE_RATE,
    ) -> None:
        self._market = market
        self._derivatives = derivatives
        self._analysis = analysis
        self._signals = signals
        self._risk_pct = risk_pct
        self._min_net_rr = min_net_rr
        self._min_quote_volume = min_quote_volume
        self._max_spread_pct = max_spread_pct
        self._fee_rate = fee_rate
        self._slippage_rate = slippage_rate

    async def scan(self, *, limit: int = 10, now_ms: int | None = None) -> ScanSummary:
        started = now_ms if now_ms is not None else int(time.time() * 1000)
        notes: list[str] = []
        # The overview is one cheap call per endpoint and ranks the whole market by volume.
        rows = await self._market.overview(limit=max(limit * 3, 12))
        liquid = [
            row for row in rows if (row.quote_volume_24h or 0.0) >= self._min_quote_volume
        ]
        if not liquid:
            notes.append(
                f"هیچ نمادی حجم ۲۴ ساعته بالای {self._min_quote_volume:,.0f} USDT نداشت"
            )
        selected = liquid[: max(limit, 1)]

        opportunities: list[Opportunity] = []
        rejected: list[Opportunity] = []
        for row in selected:
            found = await self._one(row, notes)
            if found.status == SCAN_REJECTED:
                rejected.append(found)
            else:
                opportunities.append(found)

        opportunities.sort(key=lambda item: item.score, reverse=True)
        return ScanSummary(
            started_at_ms=started,
            finished_at_ms=int(time.time() * 1000),
            scanned=len(selected),
            opportunities=tuple(opportunities),
            rejected=tuple(rejected),
            notes=tuple(notes),
        )

    async def _one(self, row: MarketSnapshot, notes: list[str]) -> Opportunity:
        symbol = row.symbol
        try:
            spec = await evaluate_symbol(
                market=self._market,
                analysis=self._analysis,
                derivatives=self._derivatives,
                signals=self._signals,
                symbol=symbol,
                risk_pct=self._risk_pct,
                min_net_rr=self._min_net_rr,
                fee_rate=self._fee_rate,
                slippage_rate=self._slippage_rate,
                tolerate_flow_error=True,
            )
        except MarketError as exc:
            logger.warning("scan of %s failed: %s", symbol, exc)
            return _rejected(symbol, f"داده در دسترس نیست: {exc}")

        if spec.flow_error is not None:
            notes.append(f"{symbol}: مشتقات در دسترس نیست ({spec.flow_error})")
        spread = spec.snapshot.spread_pct
        if spread is not None and spread > self._max_spread_pct:
            return _rejected(
                symbol, f"اسپرد {spread:.3f}٪ بالای حد {self._max_spread_pct:g}٪ است"
            )

        decision = spec.decision
        candidate = decision.candidate
        if candidate is None or decision.status == NO_TRADE:
            reason = "؛ ".join(decision.reasons) or "ستاپی شکل نگرفته"
            return _rejected(symbol, reason, direction=decision.direction)

        distance = distance_atr(spec)
        confirmations = len(candidate.confirmations)
        return Opportunity(
            symbol=symbol,
            status=decision.status,
            direction=candidate.direction,
            net_rr=candidate.net_rr,
            distance_atr=distance,
            confirmations=confirmations,
            score=rank_opportunity(
                status=decision.status,
                confirmations=confirmations,
                net_rr=candidate.net_rr,
                distance_atr=distance,
            ),
            reason="؛ ".join(decision.reasons),
            spec=spec,
        )


def _rejected(symbol: str, reason: str, *, direction: str | None = None) -> Opportunity:
    return Opportunity(
        symbol=symbol,
        status=SCAN_REJECTED,
        direction=direction,
        net_rr=None,
        distance_atr=None,
        confirmations=0,
        score=0.0,
        reason=reason,
    )
