"""Phase 10: the CHEF analyst, answering from real tool results."""

from chef.analyst.engine import (
    Analyst,
    AnalystAnswer,
    contradictions,
    missing_data,
    verdict,
)
from chef.analyst.intents import Intent, parse, symbol_in
from chef.analyst.tools import AnalystTools, ToolResult

__all__ = [
    "Analyst",
    "AnalystAnswer",
    "AnalystTools",
    "Intent",
    "ToolResult",
    "contradictions",
    "missing_data",
    "parse",
    "symbol_in",
    "verdict",
]
