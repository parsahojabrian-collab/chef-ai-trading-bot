"""Signal engine: setups, confirmation, risk/reward and tracking."""

from chef.signal_engine.engine import (
    ACTIVE,
    EXPIRED,
    INVALIDATED,
    MIN_NET_RR,
    NO_TRADE,
    WAIT,
    Candidate,
    SignalDecision,
    SignalEngine,
    apply_news,
    evaluate,
)

__all__ = [
    "ACTIVE",
    "Candidate",
    "EXPIRED",
    "INVALIDATED",
    "MIN_NET_RR",
    "NO_TRADE",
    "SignalDecision",
    "SignalEngine",
    "WAIT",
    "apply_news",
    "evaluate",
]
