"""HTTP client for the Binance USD-M Futures public market data endpoints.

Only public GET requests: no keys, no orders. Failures are typed so the caller can
tell a blocked host from a rate limit and answer «داده در دسترس نیست» instead of
showing an old number.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://fapi.binance.com"
MAX_RETRY_AFTER_SECONDS = 30.0
MAX_BACKOFF_SECONDS = 4.0


class MarketError(Exception):
    """Root of every market data failure."""


class MarketUnavailable(MarketError):
    """The exchange could not be reached or answered with a server error."""


class MarketRejected(MarketError):
    """The exchange refused us (for example a restricted location or an unknown symbol)."""


class MarketRateLimited(MarketError):
    """The minute weight budget, or the exchange's own limit, stopped the request."""


class BinanceFuturesClient:
    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 8.0,
        proxy: str | None = None,
        max_weight_1m: int = 1200,
        retry_attempts: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        now_ms: Callable[[], int] | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url, timeout=timeout, proxy=proxy or None, transport=transport
        )
        self._base_url = base_url
        self._max_weight_1m = max_weight_1m
        self._retry_attempts = max(1, retry_attempts)
        self._sleep = sleep or asyncio.sleep
        self._clock = now_ms or (lambda: int(time.time() * 1000))
        self.used_weight_1m = 0
        self.last_status: int | None = None
        self._server_time_ms: int | None = None
        self._server_time_at_ms = 0

    def now_ms(self) -> int:
        return self._clock()

    async def server_time_ms(self, *, max_age_ms: int = 60_000) -> int:
        if self._server_time_ms is not None and self._clock() - self._server_time_at_ms < max_age_ms:
            return self._server_time_ms
        payload = await self.get("/fapi/v1/time")
        server_time = int(payload["serverTime"])
        self._server_time_ms = server_time
        self._server_time_at_ms = self._clock()
        return server_time

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        attempt = 0
        while True:
            if self.used_weight_1m >= self._max_weight_1m:
                raise MarketRateLimited(
                    f"minute weight budget of {self._max_weight_1m} is used up before calling {path}"
                )
            attempt += 1
            try:
                response = await self._http.get(path, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt >= self._retry_attempts:
                    raise MarketUnavailable(f"{path}: {type(exc).__name__}") from exc
                await self._sleep(_backoff(attempt))
                continue

            self.last_status = response.status_code
            self._remember_weight(response)

            if response.status_code in (429, 418):
                retry_after = _retry_after_seconds(response)
                if attempt >= self._retry_attempts:
                    raise MarketRateLimited(
                        f"{path}: HTTP {response.status_code}, retry after {retry_after:g}s"
                    )
                logger.warning("%s rate limited, retrying in %gs", path, retry_after)
                await self._sleep(retry_after)
                continue
            if response.status_code in (403, 451):
                raise MarketRejected(f"{path}: HTTP {response.status_code}: {_message(response)}")
            if response.status_code >= 500:
                if attempt >= self._retry_attempts:
                    raise MarketUnavailable(f"{path}: HTTP {response.status_code}")
                await self._sleep(_backoff(attempt))
                continue
            if response.status_code >= 400:
                raise MarketRejected(f"{path}: HTTP {response.status_code}: {_message(response)}")

            try:
                return response.json()
            except ValueError as exc:
                raise MarketUnavailable(f"{path}: response was not JSON") from exc

    async def close(self) -> None:
        await self._http.aclose()

    def describe(self) -> dict[str, Any]:
        return {
            "base_url": self._base_url,
            "used_weight_1m": self.used_weight_1m,
            "max_weight_1m": self._max_weight_1m,
            "last_status": self.last_status,
        }

    def _remember_weight(self, response: httpx.Response) -> None:
        raw = response.headers.get("x-mbx-used-weight-1m")
        if raw is None:
            return
        try:
            self.used_weight_1m = int(raw)
        except ValueError:
            logger.debug("unreadable weight header: %r", raw)


def _backoff(attempt: int) -> float:
    return min(0.5 * (2 ** (attempt - 1)), MAX_BACKOFF_SECONDS)


def _retry_after_seconds(response: httpx.Response) -> float:
    raw = response.headers.get("retry-after")
    try:
        seconds = float(raw) if raw is not None else 5.0
    except ValueError:
        seconds = 5.0
    return min(max(seconds, 1.0), MAX_RETRY_AFTER_SECONDS)


def _message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:120] or "without a message"
    if isinstance(payload, dict):
        return str(payload.get("msg") or payload.get("code") or "without a message")
    return "without a message"
