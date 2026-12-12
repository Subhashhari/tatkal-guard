"""Periodic ``heartbeat`` log event from every pod. Kibana counts unique ``pod`` values per
service from these events to chart pod scaling (plan D14)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from tatkal_contracts.events import LogEvent

from tatkal_common.logging import get_logger

HEARTBEAT_INTERVAL_S = 10.0


class Heartbeat:
    def __init__(self) -> None:
        self._log = get_logger()

    async def tick(self) -> None:
        self._log.info(LogEvent.HEARTBEAT.value)


async def run_heartbeat(
    interval_s: float = HEARTBEAT_INTERVAL_S,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    max_iterations: int | None = None,
) -> None:
    beat = Heartbeat()
    iterations = 0
    while max_iterations is None or iterations < max_iterations:
        iterations += 1
        await beat.tick()
        await sleep(interval_s)
