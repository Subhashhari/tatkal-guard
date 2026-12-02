"""Train schedules from booking-api ``GET /v1/trains``, cached for 30 s (plan §4.3)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import datetime, timedelta

import httpx

from queue_service.domain.ports import TrainSchedule

CACHE_TTL_S = 30.0
MISS_REFRESH_AFTER_S = 2.0
ACTIVE_AFTER_OPEN = timedelta(hours=6)


class HttpTrainCatalog:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        preopen: timedelta,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._url = f"{base_url.rstrip('/')}/v1/trains"
        self._preopen = preopen
        self._monotonic = monotonic
        self._trains: dict[str, TrainSchedule] = {}
        self._fetched_at: float | None = None
        self._lock = asyncio.Lock()

    async def _refresh(self) -> None:
        resp = await self._client.get(self._url)
        resp.raise_for_status()
        self._trains = {
            t["id"]: TrainSchedule(t["id"], datetime.fromisoformat(t["tatkal_opens_at"]))
            for t in resp.json()
        }
        self._fetched_at = self._monotonic()

    async def _ensure(self, max_age_s: float) -> None:
        async with self._lock:
            age = None if self._fetched_at is None else self._monotonic() - self._fetched_at
            if age is None or age > max_age_s:
                await self._refresh()

    async def get(self, train_id: str) -> TrainSchedule | None:
        await self._ensure(CACHE_TTL_S)
        if train_id not in self._trains:
            await self._ensure(MISS_REFRESH_AFTER_S)  # newly created trains appear quickly
        return self._trains.get(train_id)

    async def open_or_opening(self, now: datetime) -> list[TrainSchedule]:
        await self._ensure(CACHE_TTL_S)
        return [
            t
            for t in self._trains.values()
            if t.opens_at - self._preopen <= now <= t.opens_at + ACTIVE_AFTER_OPEN
        ]
