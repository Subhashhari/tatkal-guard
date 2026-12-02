"""Dependency container for queue-service (plan §4.2)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

import httpx
from tatkal_common.clock import Clock, SystemClock
from tatkal_common.heartbeat import run_heartbeat
from tatkal_common.leader import LeaderLock, RedisLeaderLock, run_as_leader
from tatkal_common.redis_client import make_redis

from queue_service.adapters.jwt_issuer import JwtTokenIssuer
from queue_service.adapters.redis_queue import RedisQueueStore
from queue_service.adapters.redis_rate_limit import RedisRateLimiter
from queue_service.adapters.train_catalog_http import HttpTrainCatalog
from queue_service.domain.admitter import Admitter
from queue_service.domain.ports import QueueStore, RateLimiter, TokenIssuer, TrainCatalog
from queue_service.domain.service import QueueService
from queue_service.settings import QueueSettings
from queue_service.workers.queue_reporter import QueueReporter

Job = Callable[[], Coroutine[Any, Any, None]]


@dataclass(frozen=True)
class Container:
    settings: QueueSettings
    clock: Clock
    store: QueueStore
    issuer: TokenIssuer
    catalog: TrainCatalog
    limiter: RateLimiter
    leader: LeaderLock
    service: QueueService
    admitter: Admitter
    reporter: QueueReporter
    ready_checks: dict[str, Callable[[], Awaitable[bool]]] = field(default_factory=dict)
    resources: Sequence[Any] = ()

    def background(self) -> list[Job]:
        if not self.settings.RUN_BACKGROUND:
            return []
        s = self.settings

        async def admit() -> None:
            await run_as_leader(self.leader, "admitter", self.admitter.tick, s.ADMIT_INTERVAL_S)

        async def report() -> None:
            await run_as_leader(
                self.leader, "queue_reporter", self.reporter.tick, s.SNAPSHOT_INTERVAL_S
            )

        return [admit, report, run_heartbeat]

    async def aclose(self) -> None:
        for resource in self.resources:
            await resource.aclose()


def assemble(
    settings: QueueSettings,
    *,
    store: QueueStore,
    catalog: TrainCatalog,
    limiter: RateLimiter,
    leader: LeaderLock,
    clock: Clock,
    ready_checks: dict[str, Callable[[], Awaitable[bool]]] | None = None,
) -> Container:
    issuer = JwtTokenIssuer(settings.ADMISSION_SIGNING_KEY)
    return Container(
        settings=settings,
        clock=clock,
        store=store,
        issuer=issuer,
        catalog=catalog,
        limiter=limiter,
        leader=leader,
        service=QueueService(store, issuer, catalog, limiter, clock, settings.policy()),
        admitter=Admitter(
            store, catalog, clock, settings.ADMIT_RATE_PER_SEC, settings.ADMISSION_TTL_S
        ),
        reporter=QueueReporter(store, catalog, clock),
        ready_checks=ready_checks or {},
    )


async def build_container(settings: QueueSettings) -> Container:
    redis = make_redis(settings.REDIS_URL, max_connections=300)
    http = httpx.AsyncClient(timeout=2.0)

    async def redis_ready() -> bool:
        return bool(await redis.ping())

    container = assemble(
        settings,
        store=RedisQueueStore(redis, settings.ADMISSION_TTL_S),
        catalog=HttpTrainCatalog(
            http, settings.BOOKING_API_URL, timedelta(minutes=settings.QUEUE_PREOPEN_MINUTES)
        ),
        limiter=RedisRateLimiter(redis),
        leader=RedisLeaderLock(redis),
        clock=SystemClock(),
        ready_checks={"redis": redis_ready},
    )
    return replace(container, resources=(http, redis))
