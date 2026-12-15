"""Signal engine: setups, confirmation, risk/reward and tracking."""

from chef.signal_engine.engine import (
    ACTIVE,
    EXPIRED,
    INVALIDATED,
    MIN_NET_RR,
    NO_TRADE,
    SLIPPAGE_RATE,
    TAKER_FEE_RATE,
    WAIT,
    Candidate,
    SignalDecision,
    SignalEngine,
    apply_news,
    evaluate,
)
from chef.signal_engine.pipeline import (
    CANDLE_LIMIT,
    INTERVALS,
    Evaluation,
    evaluate_symbol,
)

__all__ = [
    "ACTIVE",
    "CANDLE_LIMIT",
    "Candidate",
    "EXPIRED",
    "Evaluation",
    "INTERVALS",
    "INVALIDATED",
    "MIN_NET_RR",
    "NO_TRADE",
    "SLIPPAGE_RATE",
    "SignalDecision",
    "SignalEngine",
    "TAKER_FEE_RATE",
    "WAIT",
    "apply_news",
    "evaluate",
    "evaluate_symbol",
]
