"""Dependency container for booking-api (plan §4.2)."""

from __future__ import annotations

import random
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import httpx
from tatkal_common.clock import Clock, SystemClock
from tatkal_common.heartbeat import run_heartbeat
from tatkal_common.leader import LeaderLock, run_as_leader

from booking_api.adapters.admission_jwt import JwtAdmissionVerifier
from booking_api.adapters.bot_http import HttpBotScorer
from booking_api.adapters.payment_http import HttpPaymentClient
from booking_api.adapters.pg_engine import create_engine, ping
from booking_api.adapters.pg_idempotency import PgIdempotencyStore
from booking_api.adapters.pg_leader import PgAdvisoryLeaderLock
from booking_api.adapters.pg_store import PgBookingStore
from booking_api.domain.ports import (
    AdmissionVerifier,
    BookingStore,
    BotScorer,
    IdempotencyStore,
    PaymentClient,
)
from booking_api.domain.service import BookingService
from booking_api.settings import BookingSettings
from booking_api.workers.hold_sweeper import HoldSweeper
from booking_api.workers.inventory_reporter import InventoryReporter

Job = Callable[[], Coroutine[Any, Any, None]]


@dataclass(frozen=True)
class Container:
    settings: BookingSettings
    clock: Clock
    store: BookingStore
    idempotency: IdempotencyStore
    payments: PaymentClient
    bots: BotScorer
    admission: AdmissionVerifier
    leader: LeaderLock
    service: BookingService
    sweeper: HoldSweeper
    reporter: InventoryReporter
    chaos: random.Random
    ready_checks: dict[str, Callable[[], Awaitable[bool]]] = field(default_factory=dict)
    resources: Sequence[Any] = ()

    def background(self) -> list[Job]:
        if not self.settings.RUN_BACKGROUND:
            return []
        s = self.settings

        async def sweeper() -> None:
            await run_as_leader(self.leader, "hold_sweeper", self.sweeper.tick, s.SWEEP_INTERVAL_S)

        async def reporter() -> None:
            await run_as_leader(
                self.leader, "inventory_reporter", self.reporter.tick, s.INVENTORY_INTERVAL_S
            )

        return [sweeper, reporter, run_heartbeat]

    async def aclose(self) -> None:
        for resource in self.resources:
            close = getattr(resource, "aclose", None) or resource.dispose
            await close()


def assemble(
    settings: BookingSettings,
    *,
    store: BookingStore,
    idempotency: IdempotencyStore,
    payments: PaymentClient,
    bots: BotScorer,
    admission: AdmissionVerifier,
    leader: LeaderLock,
    clock: Clock,
    ready_checks: dict[str, Callable[[], Awaitable[bool]]] | None = None,
) -> Container:
    service = BookingService(
        store, idempotency, payments, bots, admission, clock, settings.policy()
    )
    return Container(
        settings=settings,
        clock=clock,
        store=store,
        idempotency=idempotency,
        payments=payments,
        bots=bots,
        admission=admission,
        leader=leader,
        service=service,
        sweeper=HoldSweeper(store, payments, clock),
        reporter=InventoryReporter(store, clock),
        chaos=random.Random(),  # noqa: S311 - chaos injection, not cryptography
        ready_checks=ready_checks or {},
    )


async def build_container(settings: BookingSettings) -> Container:
    engine = create_engine(
        settings.DATABASE_URL,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
    )
    limits = httpx.Limits(max_connections=500, max_keepalive_connections=100)
    pay_http = httpx.AsyncClient(timeout=settings.PAYMENT_TIMEOUT_MS / 1000, limits=limits)
    bot_http = httpx.AsyncClient(timeout=settings.BOT_CHECK_TIMEOUT_MS / 1000, limits=limits)

    async def db_ready() -> bool:
        return await ping(engine)

    container = assemble(
        settings,
        store=PgBookingStore(engine),
        idempotency=PgIdempotencyStore(engine),
        payments=HttpPaymentClient(pay_http, settings.PAYMENT_URL, settings.PAYMENT_MAX_ATTEMPTS),
        bots=HttpBotScorer(bot_http, settings.BOT_DETECTOR_URL, settings.BOT_CHECK_TIMEOUT_MS),
        admission=JwtAdmissionVerifier(settings.ADMISSION_SIGNING_KEY),
        leader=PgAdvisoryLeaderLock(engine),
        clock=SystemClock(),
        ready_checks={"database": db_ready},
    )
    return replace(container, resources=(pay_http, bot_http, engine))
