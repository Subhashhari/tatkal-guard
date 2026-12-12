"""In-memory PaymentStore and container factory for payment-mock unit tests."""

from __future__ import annotations

import asyncio
import random

from payment_mock.container import Container
from payment_mock.domain.processor import PaymentProcessor, PaymentRecord
from payment_mock.settings import PaymentSettings
from tatkal_common.clock import FixedClock


class InMemoryPaymentStore:
    def __init__(self) -> None:
        self.records: dict[str, PaymentRecord] = {}

    async def put_if_absent(self, key: str, record: PaymentRecord, ttl_s: int) -> PaymentRecord:
        del ttl_s
        await asyncio.sleep(0)
        return self.records.setdefault(key, record)

    async def get(self, key: str) -> PaymentRecord | None:
        return self.records.get(key)


class RecordingSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        await asyncio.sleep(0)


def make_processor(
    store: InMemoryPaymentStore | None = None,
    *,
    seed: int = 7,
    latency_ms: int = 50,
    failure_rate: float = 0.0,
    allow_forced: bool = False,
    sleep: RecordingSleep | None = None,
) -> PaymentProcessor:
    return PaymentProcessor(
        store=store or InMemoryPaymentStore(),
        rng=random.Random(seed),
        sleep=sleep or RecordingSleep(),
        clock=FixedClock(),
        latency_ms=latency_ms,
        failure_rate=failure_rate,
        allow_forced_outcome=allow_forced,
    )


def make_container(allow_forced: bool = False, failure_rate: float = 0.0) -> Container:
    settings = PaymentSettings(
        MOCK_ALLOW_FORCED_OUTCOME=allow_forced, PAYMENT_FAILURE_RATE=failure_rate, VERSION="t1"
    )
    store = InMemoryPaymentStore()

    async def ready() -> bool:
        return True

    return Container(
        settings=settings,
        clock=FixedClock(),
        store=store,
        processor=make_processor(store, allow_forced=allow_forced, failure_rate=failure_rate),
        ready_checks={"redis": ready},
    )
