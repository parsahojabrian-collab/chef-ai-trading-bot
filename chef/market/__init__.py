"""Market data for Binance USD-M Futures. Nothing here guesses a number."""

from chef.market.client import (
    BinanceFuturesClient,
    MarketError,
    MarketRateLimited,
    MarketRejected,
    MarketUnavailable,
)
from chef.market.models import Candle, MarketSnapshot, SymbolInfo
from chef.market.service import MarketDataService
from chef.market.validation import INTERVAL_MS

__all__ = [
    "BinanceFuturesClient",
    "Candle",
    "INTERVAL_MS",
    "MarketDataService",
    "MarketError",
    "MarketRateLimited",
    "MarketRejected",
    "MarketSnapshot",
    "MarketUnavailable",
    "SymbolInfo",
]
