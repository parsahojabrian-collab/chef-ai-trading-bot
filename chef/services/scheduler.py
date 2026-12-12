"""A periodic job without a scheduler dependency.

One coroutine, one interval, and a stop that does not wait for the next tick. A
failure inside the job is logged and the next tick still runs.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)


class PeriodicTask:
    def __init__(
        self,
        *,
        action: Callable[[], Awaitable[None]],
        interval_seconds: float,
        name: str = "periodic",
    ) -> None:
        self._action = action
        self._interval = max(float(interval_seconds), 1.0)
        self._name = name
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        logger.info("%s started, every %gs", self._name, self._interval)
        self._task = asyncio.create_task(self._loop(), name=self._name)

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stop.set()
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        logger.info("%s stopped", self._name)

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self._action()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("%s failed; the next tick still runs", self._name)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except asyncio.TimeoutError:
                continue
