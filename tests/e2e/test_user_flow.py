"""join -> admitted -> book -> confirmed, entirely through the web gateway."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from conftest import WEB_URL, admitted_token, booking_body, create_train, user_headers

pytestmark = pytest.mark.e2e


@pytest.fixture
async def web() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=WEB_URL, timeout=30) as c:
        yield c


async def test_user_flow(web: httpx.AsyncClient) -> None:
    train_id = await create_train(web, "FLOW", seats=3)
    h = user_headers(f"flow_{uuid.uuid4().hex[:8]}")
    token = await admitted_token(web, train_id, h)
    r = await web.post(
        "/api/booking/v1/bookings",
        json=booking_body(train_id),
        headers={**h, "Authorization": f"Bearer {token}", "Idempotency-Key": uuid.uuid4().hex},
    )
    assert r.status_code == 201, r.text
    booking = r.json()
    assert booking["status"] == "CONFIRMED"
    assert booking["seat_no"] == 1
    got = await web.get(f"/api/booking/v1/bookings/{booking['booking_id']}", headers=h)
    assert got.status_code == 200
    assert got.json()["payment_id"] == booking["payment_id"]
    train = await web.get(f"/api/booking/v1/trains/{train_id}")
    assert train.json()["seats_left"] == 2
    stats = await web.get(f"/api/queue/v1/queue/{train_id}/stats")
    assert stats.json()["admitted_total"] >= 1


async def test_booking_without_admission_is_rejected(web: httpx.AsyncClient) -> None:
    train_id = await create_train(web, "NOADM", seats=1)
    h = user_headers("sneaky_user")
    r = await web.post(
        "/api/booking/v1/bookings",
        json=booking_body(train_id),
        headers={**h, "Idempotency-Key": uuid.uuid4().hex},
    )
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "ADMISSION_INVALID"
