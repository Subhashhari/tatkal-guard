"""A request with naive-bot telemetry is blocked with 403 BOT_SUSPECTED and holds no seat."""

from __future__ import annotations

import uuid

import httpx
import pytest
from conftest import WEB_URL, admitted_token, booking_body, create_train, unique_ip

pytestmark = pytest.mark.e2e

BOT_TELEMETRY = {"form_fill_ms": 120, "page_dwell_ms": 300, "mouse_moves": 0, "key_presses": 1}


async def test_bot_is_blocked() -> None:
    async with httpx.AsyncClient(base_url=WEB_URL, timeout=30) as web:
        train_id = await create_train(web, "BOT", seats=2)
        h = {"X-User-Id": f"bot_{uuid.uuid4().hex[:8]}", "X-Sim-Client-Ip": unique_ip(),
             "User-Agent": "python-requests/2.32.3", "X-Sim-Actor": "naive_bot"}  # fmt: skip
        token = await admitted_token(web, train_id, h, submit_after_s=0)  # bots don't wait
        r = await web.post(
            "/api/booking/v1/bookings",
            json=booking_body(train_id, telemetry=BOT_TELEMETRY),
            headers={**h, "Authorization": f"Bearer {token}", "Idempotency-Key": uuid.uuid4().hex},
        )
        assert r.status_code == 403, r.text
        assert r.json()["error"]["code"] == "BOT_SUSPECTED"
        train = await web.get(f"/api/booking/v1/trains/{train_id}")
        assert train.json()["seats_left"] == 2
