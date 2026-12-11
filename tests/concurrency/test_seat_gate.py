"""Concurrency gate (plan §6.2): 5,000 simultaneous bookings on 100 seats.

Pass criteria: exactly 100 x 201, 4,900 x 409 (SOLD_OUT / SEATS_EXHAUSTED), zero 5xx, zero
transport errors, seats exactly {1..100}, invariants ok, DB shows 100 CONFIRMED / 100 BOOKED /
0 HELD, and 50 retries with the same idempotency keys return the identical booking ids.
The report is written to reports/concurrency-gate.json and archived by Jenkins.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import (
    ADMIN_API_KEY,
    BOOKING_URL,
    BROWSER_UA,
    DATABASE_URL,
    HUMAN_TELEMETRY,
    create_train,
    mint_token,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.concurrency

REQUESTS = 5_000
SEATS = 100
RETRIES = 50
MAX_CONNECTIONS = 1000
CLIENT_SHARDS = 20
REPORT = Path(__file__).resolve().parents[2] / "reports" / "concurrency-gate.json"


class Attempt:
    def __init__(self, train_id: str, i: int) -> None:
        self.user_id = f"gate_{i:05d}"
        self.key = uuid.uuid4().hex
        self.headers = {
            "X-User-Id": self.user_id,
            "Idempotency-Key": self.key,
            "Authorization": f"Bearer {mint_token(self.user_id, train_id)}",
            "User-Agent": BROWSER_UA,
            "X-Forwarded-For": f"10.{i // 250 % 250}.{i % 250}.1",
        }
        self.body = {
            "train_id": train_id,
            "passenger": {"name": f"Gate Passenger {i}", "age": 30},
            "telemetry": HUMAN_TELEMETRY,
        }
        self.status: int | None = None
        self.payload: dict[str, Any] = {}
        self.error: str | None = None
        self.latency_ms = 0.0

    def __repr__(self) -> str:
        return (
            f"Attempt({self.user_id}, status={self.status}, error={self.error!r}, "
            f"latency_ms={self.latency_ms:.0f})"
        )


async def _fire(client: httpx.AsyncClient, attempt: Attempt, go: asyncio.Event) -> None:
    await go.wait()
    start = time.perf_counter()
    try:
        r = await client.post("/v1/bookings", json=attempt.body, headers=attempt.headers)
        attempt.status = r.status_code
        attempt.payload = r.json()
    except httpx.HTTPError as exc:
        # Keep the exception type *and* message: "ReadError" alone does not say whether the
        # connection was refused, reset mid-response or never got a response.
        attempt.error = f"{type(exc).__name__}: {exc!r}"
    attempt.latency_ms = (time.perf_counter() - start) * 1000


def _pct(values: list[float], q: int) -> float:
    return round(statistics.quantiles(values, n=100)[q - 1], 1) if len(values) > 1 else 0.0


async def test_5000_requests_100_seats() -> None:
    async with httpx.AsyncClient(base_url=BOOKING_URL, timeout=60) as client:
        train_id = await create_train(
            client, "GATE", seats=SEATS, opens_in_s=-60, admin_path="/v1/admin/trains"
        )
        attempts = [Attempt(train_id, i) for i in range(REQUESTS)]
        go = asyncio.Event()
        # 1,000 connections in total, sharded over CLIENT_SHARDS pools: a single httpx pool
        # with 1,000 connections makes the *client* CPU-bound (linear pool scans per request).
        shard_limits = httpx.Limits(
            max_connections=MAX_CONNECTIONS // CLIENT_SHARDS,
            max_keepalive_connections=MAX_CONNECTIONS // CLIENT_SHARDS,
        )
        shards = [
            httpx.AsyncClient(base_url=BOOKING_URL, timeout=60, limits=shard_limits)
            for _ in range(CLIENT_SHARDS)
        ]
        tasks = [
            asyncio.create_task(_fire(shards[i % CLIENT_SHARDS], a, go))
            for i, a in enumerate(attempts)
        ]
        await asyncio.sleep(0.5)  # let every coroutine reach the barrier
        started = time.perf_counter()
        go.set()
        await asyncio.gather(*tasks)
        duration_s = time.perf_counter() - started
        for shard in shards:
            await shard.aclose()

        ok = [a for a in attempts if a.status == 201]
        sold_out = [
            a
            for a in attempts
            if a.status == 409
            and a.payload.get("error", {}).get("code") in ("SOLD_OUT", "SEATS_EXHAUSTED")
        ]
        server_errors = [a for a in attempts if a.status is not None and a.status >= 500]
        transport_errors = [a for a in attempts if a.error is not None]
        others = [
            a for a in attempts if a not in ok and a not in sold_out and a.status not in (None,)
        ]
        seats = sorted(a.payload["seat_no"] for a in ok)

        invariants = (
            await client.get("/v1/admin/invariants", headers={"X-Admin-Key": ADMIN_API_KEY})
        ).json()
        report_train = next(t for t in invariants["trains"] if t["train_id"] == train_id)

        engine = create_async_engine(DATABASE_URL)
        async with engine.connect() as conn:
            db = (
                await conn.execute(
                    text(
                        "SELECT"
                        " (SELECT count(*) FROM bookings WHERE train_id=:t AND status='CONFIRMED'),"
                        " (SELECT count(*) FROM seats WHERE train_id=:t AND status='BOOKED'),"
                        " (SELECT count(*) FROM seats WHERE train_id=:t AND status='HELD')"
                    ),
                    {"t": train_id},
                )
            ).one()
        await engine.dispose()

        retry_sample = ok[:RETRIES]
        retried = await asyncio.gather(
            *(client.post("/v1/bookings", json=a.body, headers=a.headers) for a in retry_sample)
        )
        retry_same = sum(
            1
            for a, r in zip(retry_sample, retried, strict=True)
            if r.status_code == 201 and r.json()["booking_id"] == a.payload["booking_id"]
        )
        engine2 = create_async_engine(DATABASE_URL)
        async with engine2.connect() as conn:
            confirmed_after = (
                await conn.execute(
                    text("SELECT count(*) FROM bookings WHERE train_id=:t AND status='CONFIRMED'"),
                    {"t": train_id},
                )
            ).scalar_one()
        await engine2.dispose()

    latencies = [a.latency_ms for a in attempts if a.status is not None]
    report = {
        "train_id": train_id,
        "requests": REQUESTS,
        "seats": SEATS,
        "created_201": len(ok),
        "sold_out_409": len(sold_out),
        "other_status": sorted({a.status for a in others if a.status is not None}),
        "server_errors_5xx": len(server_errors),
        "transport_errors": len(transport_errors),
        "transport_error_samples": [repr(a) for a in transport_errors[:5]],
        "duplicate_seats": len(seats) - len(set(seats)),
        "seats_are_1_to_100": seats == list(range(1, SEATS + 1)),
        "invariants_ok": invariants["ok"],
        "train_invariants": report_train,
        "db_confirmed": db[0],
        "db_booked_seats": db[1],
        "db_held_seats": db[2],
        "retries_same_booking": retry_same,
        "db_confirmed_after_retries": confirmed_after,
        "duration_s": round(duration_s, 2),
        "latency_ms_p50": _pct(latencies, 50),
        "latency_ms_p95": _pct(latencies, 95),
        "latency_ms_max": round(max(latencies), 1) if latencies else 0.0,
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n")
    print("\nconcurrency gate:", json.dumps(report, indent=2))

    assert report["transport_errors"] == 0, transport_errors[:3]
    assert report["server_errors_5xx"] == 0
    assert report["created_201"] == SEATS
    assert report["sold_out_409"] == REQUESTS - SEATS
    assert report["seats_are_1_to_100"]
    assert report["invariants_ok"]
    assert (db[0], db[1], db[2]) == (SEATS, SEATS, 0)
    assert retry_same == min(RETRIES, len(ok))
    assert confirmed_after == SEATS
    assert duration_s < 120
