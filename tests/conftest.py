"""Shared helpers for cross-service suites (e2e, concurrency) run against the compose stack.

Endpoints and keys come from the environment (exported by scripts/ci/lib/compose.sh and
lib/stack.sh); defaults match deploy/compose/.env.example and the host port map (plan §0.3).
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt

WEB_URL = os.environ.get("WEB_URL", "http://localhost:8080")
BOOKING_URL = os.environ.get("BOOKING_URL", "http://localhost:18000")
ADMIN_API_KEY = os.environ.get("ADMIN_API_KEY", "dev-only-admin-key")
SIGNING_KEY = os.environ.get(
    "ADMISSION_SIGNING_KEY", "dev-only-admission-signing-key-not-a-secret-0001"
)
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+asyncpg://tatkal:tatkal-dev-only@localhost:55432/tatkal"
)
GIT_SHA = os.environ.get("GIT_SHA", "")

HUMAN_TELEMETRY: dict[str, Any] = {
    "form_fill_ms": 24_000,
    "page_dwell_ms": 41_000,
    "mouse_moves": 130,
    "key_presses": 38,
    "paste_used": False,
    "js_enabled": True,
}
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/141.0 Safari/537.36"
)


def unique_ip() -> str:
    n = uuid.uuid4().int
    return f"10.{n % 250}.{(n >> 8) % 250}.{(n >> 16) % 250 + 1}"


def user_headers(user_id: str, ip: str | None = None) -> dict[str, str]:
    return {"X-User-Id": user_id, "X-Sim-Client-Ip": ip or unique_ip(), "User-Agent": BROWSER_UA}


def mint_token(user_id: str, train_id: str, ttl_s: int = 600) -> str:
    now = int(time.time())
    claims = {
        "iss": "tatkalguard-queue",
        "sub": user_id,
        "train_id": train_id,
        "jti": uuid.uuid4().hex,
        "iat": now - 30,
        "exp": now + ttl_s,
    }
    return jwt.encode(claims, SIGNING_KEY, algorithm="HS256")


async def create_train(
    client: httpx.AsyncClient,
    prefix: str = "T",
    seats: int = 5,
    opens_in_s: int = -60,
    admin_path: str = "/api/booking/v1/admin/trains",
) -> str:
    train_id = f"{prefix}-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)
    body = {
        "id": train_id,
        "name": f"{prefix} Express",
        "journey_date": (now + timedelta(days=1)).date().isoformat(),
        "tatkal_opens_at": (now + timedelta(seconds=opens_in_s)).isoformat(),
        "fare_paise": 125_000,
        "total_seats": seats,
    }
    r = await client.post(admin_path, json=body, headers={"X-Admin-Key": ADMIN_API_KEY})
    assert r.status_code == 201, r.text
    return train_id


# A person submits the passenger form seconds after admission (training profile: median 30 s);
# naive bots submit within 20-500 ms. The detector scores this gap (admission_age_ms), so a
# "human" test that books instantly sits on the block threshold and fails at random.
HUMAN_SUBMIT_DELAY_S = 2.5


async def admitted_token(
    client: httpx.AsyncClient,
    train_id: str,
    headers: dict[str, str],
    timeout_s: float = 45,
    submit_after_s: float = HUMAN_SUBMIT_DELAY_S,
) -> str:
    """Join the waiting room through the gateway, poll until admitted, then wait as long as a
    person filling in the form would (``submit_after_s=0`` behaves like a bot)."""
    deadline = time.monotonic() + timeout_s
    url = f"/api/queue/v1/queue/{train_id}"
    r = await client.post(f"{url}/join", headers=headers)
    while time.monotonic() < deadline:
        if r.status_code == 404:  # queue-service catalogue refreshes on a miss after 2 s
            await asyncio.sleep(1)
            r = await client.post(f"{url}/join", headers=headers)
            continue
        body = r.json()
        if body.get("state") == "ADMITTED":
            await asyncio.sleep(submit_after_s)
            return str(body["admission_token"])
        assert r.status_code in (200, 202), r.text
        await asyncio.sleep(0.5)
        r = await client.get(f"{url}/status", headers=headers)
    raise AssertionError(f"not admitted within {timeout_s}s: {r.status_code} {r.text}")


def booking_body(train_id: str, name: str = "E2E Passenger", **kw: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "train_id": train_id,
        "passenger": {"name": name, "age": 30},
        "telemetry": HUMAN_TELEMETRY,
    }
    body.update(kw)
    return body
