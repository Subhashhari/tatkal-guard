"""The same Idempotency-Key sent 10 times concurrently creates exactly one booking."""

from __future__ import annotations

import asyncio
import uuid

import httpx
import pytest
from conftest import WEB_URL, admitted_token, booking_body, create_train, user_headers

pytestmark = pytest.mark.e2e


async def test_concurrent_retries_create_one_booking() -> None:
    async with httpx.AsyncClient(base_url=WEB_URL, timeout=30) as web:
        train_id = await create_train(web, "IDEM", seats=5)
        h = user_headers(f"idem_{uuid.uuid4().hex[:8]}")
        token = await admitted_token(web, train_id, h)
        headers = {**h, "Authorization": f"Bearer {token}", "Idempotency-Key": uuid.uuid4().hex}
        responses = await asyncio.gather(
            *(
                web.post("/api/booking/v1/bookings", json=booking_body(train_id), headers=headers)
                for _ in range(10)
            )
        )
        codes = [r.status_code for r in responses]
        assert set(codes) <= {201, 409}, codes
        in_progress = [r for r in responses if r.status_code == 409]
        assert all(r.json()["error"]["code"] == "REQUEST_IN_PROGRESS" for r in in_progress)
        ok = [r.json()["booking_id"] for r in responses if r.status_code == 201]
        assert ok and len(set(ok)) == 1
        final = await web.post(
            "/api/booking/v1/bookings", json=booking_body(train_id), headers=headers
        )
        assert final.status_code == 201
        assert final.json()["booking_id"] == ok[0]
        assert final.headers.get("idempotent-replay") == "true"
        train = await web.get(f"/api/booking/v1/trains/{train_id}")
        assert train.json()["seats_left"] == 4
