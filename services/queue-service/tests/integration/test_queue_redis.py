"""queue-service on real Redis: concurrent joins and the real-time admission rate (plan M8)."""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from queue_service.adapters.redis_queue import RedisQueueStore
from queue_service.domain.admitter import Admitter
from queue_service.domain.ports import TrainSchedule
from tatkal_common.clock import SystemClock
from tatkal_common.redis_client import make_redis

pytestmark = pytest.mark.integration

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:56379/0")


class OneTrain:
    def __init__(self, train_id: str, opens_at: datetime) -> None:
        self.train = TrainSchedule(train_id, opens_at)

    async def get(self, train_id: str) -> TrainSchedule | None:
        return self.train if train_id == self.train.id else None

    async def open_or_opening(self, now: datetime) -> list[TrainSchedule]:
        return [self.train]


async def test_2000_concurrent_joins_get_unique_positions() -> None:
    redis = make_redis(REDIS_URL, max_connections=200)
    store = RedisQueueStore(redis)
    train = f"QT-{uuid.uuid4().hex[:8]}"
    positions = await asyncio.gather(*(store.join(train, f"user_{i:05d}") for i in range(2000)))
    assert sorted(positions) == list(range(2000))
    # rejoining is idempotent
    first_50 = sorted(range(2000), key=lambda i: positions[i])[:50]
    again = await asyncio.gather(*(store.join(train, f"user_{i:05d}") for i in first_50))
    assert again == list(range(50))
    assert await store.length(train) == 2000
    await redis.aclose()


async def test_admission_rate_within_5_percent_over_10s() -> None:
    redis = make_redis(REDIS_URL, max_connections=50)
    store = RedisQueueStore(redis)
    train = f"QR-{uuid.uuid4().hex[:8]}"
    for i in range(2000):
        await store.join(train, f"user_{i:05d}")
    admitter = Admitter(
        store, OneTrain(train, datetime.now(UTC) - timedelta(seconds=1)), SystemClock(), 50, 300
    )
    await admitter.tick()  # records the start
    start = time.monotonic()
    while time.monotonic() - start < 10:
        await asyncio.sleep(0.2)
        await admitter.tick()
    elapsed = time.monotonic() - start
    admitted = await store.admitted_total(train)
    expected = 50 * elapsed
    assert abs(admitted - expected) <= 0.05 * expected, (admitted, expected)
    first = await store.admission(train, "user_00000")
    assert first is not None and first.jti
    await redis.aclose()
