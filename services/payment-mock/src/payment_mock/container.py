"""Dependency container for payment-mock (plan §4.2)."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import redis.asyncio as aioredis
from tatkal_common.clock import Clock, SystemClock

from payment_mock.adapters.redis_store import RedisPaymentStore
from payment_mock.domain.processor import PaymentProcessor, PaymentStore
from payment_mock.settings import PaymentSettings


@dataclass(frozen=True)
class Container:
    settings: PaymentSettings
    clock: Clock
    store: PaymentStore
    processor: PaymentProcessor
    ready_checks: dict[str, Callable[[], Awaitable[bool]]] = field(default_factory=dict)
    resources: Sequence[Any] = ()

    async def aclose(self) -> None:
        for resource in self.resources:
            await resource.aclose()


def make_processor(
    settings: PaymentSettings, store: PaymentStore, clock: Clock
) -> PaymentProcessor:
    return PaymentProcessor(
        store=store,
        rng=random.Random(settings.seed()),  # noqa: S311 - simulation, not cryptography
        sleep=asyncio.sleep,
        clock=clock,
        latency_ms=settings.PAYMENT_LATENCY_MS,
        failure_rate=settings.PAYMENT_FAILURE_RATE,
        allow_forced_outcome=settings.MOCK_ALLOW_FORCED_OUTCOME,
    )


async def build_container(settings: PaymentSettings) -> Container:
    redis = aioredis.from_url(settings.REDIS_URL, decode_responses=False, max_connections=200)
    clock = SystemClock()
    store = RedisPaymentStore(redis)

    async def redis_ready() -> bool:
        return bool(await redis.ping())

    return Container(
        settings=settings,
        clock=clock,
        store=store,
        processor=make_processor(settings, store, clock),
        ready_checks={"redis": redis_ready},
        resources=(redis,),
    )
