"""payment-mock against real Redis: 100 concurrent same-key calls -> one payment_id."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from payment_mock.container import build_container
from payment_mock.main import create_app
from payment_mock.settings import PaymentSettings

pytestmark = pytest.mark.integration

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:56379/0")


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    container = await build_container(
        PaymentSettings(REDIS_URL=REDIS_URL, PAYMENT_LATENCY_MS=20, PAYMENT_FAILURE_RATE=0.2)
    )
    app = create_app(container)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://pm") as c:
        yield c
    await container.aclose()


async def test_100_concurrent_same_key_calls_yield_one_payment(client: httpx.AsyncClient) -> None:
    key = f"booking:{uuid.uuid4()}"
    body = {"booking_id": str(uuid.uuid4()), "user_id": "user_x", "amount_paise": 99}
    responses = await asyncio.gather(
        *(
            client.post("/v1/payments", json=body, headers={"Idempotency-Key": key})
            for _ in range(100)
        )
    )
    assert {r.status_code for r in responses} == {201}
    assert len({r.json()["payment_id"] for r in responses}) == 1
    assert len({r.json()["status"] for r in responses}) == 1
    assert sum(1 for r in responses if not r.json()["idempotent_replay"]) == 1


async def test_ready_check_pings_redis(client: httpx.AsyncClient) -> None:
    r = await client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"]["redis"] is True
