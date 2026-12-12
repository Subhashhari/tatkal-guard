"""A forced payment failure returns 402, marks the booking FAILED and releases the seat."""

from __future__ import annotations

import uuid

import httpx
import pytest
from conftest import WEB_URL, admitted_token, booking_body, create_train, user_headers

pytestmark = pytest.mark.e2e


async def test_payment_failure_releases_seat() -> None:
    async with httpx.AsyncClient(base_url=WEB_URL, timeout=30) as web:
        train_id = await create_train(web, "PAYFAIL", seats=1)
        h = user_headers(f"pay_{uuid.uuid4().hex[:8]}")
        token = await admitted_token(web, train_id, h)
        r = await web.post(
            "/api/booking/v1/bookings",
            json=booking_body(train_id),
            headers={
                **h,
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": uuid.uuid4().hex,
                "X-Mock-Outcome": "fail",
            },
        )
        assert r.status_code == 402, r.text
        assert r.json()["error"]["code"] == "PAYMENT_FAILED"
        train = await web.get(f"/api/booking/v1/trains/{train_id}")
        assert train.json()["seats_left"] == 1
        # the released seat can be booked again
        retry = await web.post(
            "/api/booking/v1/bookings",
            json=booking_body(train_id),
            headers={**h, "Authorization": f"Bearer {token}", "Idempotency-Key": uuid.uuid4().hex},
        )
        assert retry.status_code == 201
        assert retry.json()["seat_no"] == 1
