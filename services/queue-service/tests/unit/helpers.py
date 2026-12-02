"""queue-service test helpers: fakeredis-backed container with a static catalog."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import fakeredis
import httpx
from queue_service.adapters.redis_queue import RedisQueueStore
from queue_service.adapters.redis_rate_limit import RedisRateLimiter
from queue_service.container import Container, assemble
from queue_service.domain.ports import TrainSchedule
from queue_service.main import create_app
from queue_service.settings import QueueSettings
from tatkal_common.clock import FixedClock
from tatkal_common.leader import RedisLeaderLock

KEY = "queue-unit-signing-key-0123456789abcdef"
OPENS = datetime(2026, 12, 10, 4, 30, tzinfo=UTC)


class StaticTrainCatalog:
    def __init__(self, trains: dict[str, datetime] | None = None, preopen_min: int = 15) -> None:
        self.trains = {k: TrainSchedule(k, v) for k, v in (trains or {"T-1": OPENS}).items()}
        self.preopen = timedelta(minutes=preopen_min)

    async def get(self, train_id: str) -> TrainSchedule | None:
        return self.trains.get(train_id)

    async def open_or_opening(self, now: datetime) -> list[TrainSchedule]:
        return [
            t
            for t in self.trains.values()
            if t.opens_at - self.preopen <= now <= t.opens_at + timedelta(hours=6)
        ]


def make_container(
    clock: FixedClock,
    redis: fakeredis.FakeAsyncRedis | None = None,
    catalog: StaticTrainCatalog | None = None,
    **settings: Any,
) -> Container:
    redis = redis or fakeredis.FakeAsyncRedis()
    base: dict[str, Any] = {
        "ADMISSION_SIGNING_KEY": KEY,
        "RUN_BACKGROUND": False,
        "ADMIT_RATE_PER_SEC": 10,
        "VERSION": "q1",
    }
    base.update(settings)
    s = QueueSettings(**base)

    async def ready() -> bool:
        return True

    return assemble(
        s,
        store=RedisQueueStore(redis, s.ADMISSION_TTL_S),
        catalog=catalog or StaticTrainCatalog(),
        limiter=RedisRateLimiter(redis, now=lambda: clock.now().timestamp()),
        leader=RedisLeaderLock(redis),
        clock=clock,
        ready_checks={"redis": ready},
    )


def client(container: Container) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=create_app(container), raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://queue")
