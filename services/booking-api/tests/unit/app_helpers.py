"""Build booking-api apps over in-memory fakes, and mint admission tokens for tests."""

from __future__ import annotations

import time
import uuid
from typing import Any

import httpx
import jwt
from booking_api.adapters.admission_jwt import JwtAdmissionVerifier
from booking_api.container import Container, assemble
from booking_api.main import create_app
from booking_api.settings import BookingSettings
from fakes import FakeBotScorer, FakePaymentClient, InMemoryBookingStore, InMemoryIdempotencyStore
from tatkal_common.clock import FixedClock
from tatkal_contracts.queue import ADMISSION_ISSUER

SIGNING_KEY = "unit-test-signing-key-0123456789abcdef"
ADMIN_KEY = "unit-admin-key"


class AlwaysLeader:
    async def acquire(self, name: str, ttl_ms: int) -> bool:
        return True

    async def release(self, name: str) -> None:
        return None


def token(
    user_id: str, train_id: str, now: float | None = None, ttl: int = 300, **extra: Any
) -> str:
    key = str(extra.pop("key", SIGNING_KEY))
    iat = int(now if now is not None else time.time())
    claims = {
        "iss": ADMISSION_ISSUER,
        "sub": user_id,
        "train_id": train_id,
        "jti": uuid.uuid4().hex,
        "iat": iat,
        "exp": iat + ttl,
        **extra,
    }
    return jwt.encode(claims, key, algorithm="HS256")


def make_container(
    store: InMemoryBookingStore,
    clock: FixedClock,
    payments: FakePaymentClient | None = None,
    bots: FakeBotScorer | None = None,
    **settings: Any,
) -> Container:
    base: dict[str, Any] = {
        "ADMISSION_SIGNING_KEY": SIGNING_KEY,
        "ADMIN_API_KEY": ADMIN_KEY,
        "RUN_BACKGROUND": False,
        "VERSION": "unit1",
    }
    base.update(settings)

    async def ready() -> bool:
        return True

    return assemble(
        BookingSettings(**base),
        store=store,
        idempotency=InMemoryIdempotencyStore(),
        payments=payments or FakePaymentClient(),
        bots=bots or FakeBotScorer(),
        admission=JwtAdmissionVerifier(SIGNING_KEY),
        leader=AlwaysLeader(),
        clock=clock,
        ready_checks={"database": ready},
    )


def client(container: Container) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=create_app(container), raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://booking")
