"""Full booking-api app on real Postgres; payment-mock and bot-detector mocked with respx."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
import respx
from booking_api.container import build_container
from booking_api.domain.models import BookingStatus, ReserveCommand
from booking_api.main import create_app
from booking_api.settings import BookingSettings
from conftest import DATABASE_URL, TrainFactory
from tatkal_contracts.queue import ADMISSION_ISSUER

pytestmark = pytest.mark.integration

KEY = "integration-signing-key-0123456789abcdef"
PAY = "http://payment-mock:8003"
BOT = "http://bot-detector:8002"


def tok(user: str, train: str) -> str:
    now = int(time.time())
    claims = {"iss": ADMISSION_ISSUER, "sub": user, "train_id": train, "jti": uuid.uuid4().hex,
              "iat": now - 3, "exp": now + 300}  # fmt: skip
    return jwt.encode(claims, KEY, algorithm="HS256")


@pytest.fixture
async def app_client() -> AsyncIterator[tuple[httpx.AsyncClient, object]]:
    settings = BookingSettings(
        DATABASE_URL=DATABASE_URL,
        ADMISSION_SIGNING_KEY=KEY,
        ADMIN_API_KEY="admin-int",
        PAYMENT_URL=PAY,
        BOT_DETECTOR_URL=BOT,
        RUN_BACKGROUND=False,
    )
    container = await build_container(settings)
    app = create_app(container)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://booking"
    ) as c:
        yield c, container
    await container.aclose()


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as r:
        r.route(host="booking").pass_through()
        yield r


def mock_dependencies(router: respx.MockRouter, payment_status: str = "SUCCEEDED") -> None:
    router.post(f"{BOT}/v1/score").mock(
        return_value=httpx.Response(
            200,
            json={
                "bot_probability": 0.01,
                "is_bot": False,
                "threshold": 0.5,
                "model_version": "m1",
                "reasons": [],
            },
        )
    )
    counter = {"n": 0}

    def pay(request: httpx.Request) -> httpx.Response:
        counter["n"] += 1
        return httpx.Response(
            201, json={"payment_id": f"p{counter['n']}", "status": payment_status}
        )

    router.post(f"{PAY}/v1/payments").mock(side_effect=pay)


def book(c: httpx.AsyncClient, train: str, user: str, key: str | None = None):  # type: ignore[no-untyped-def]
    return c.post(
        "/v1/bookings",
        json={"train_id": train, "passenger": {"name": "Int", "age": 30}},
        headers={
            "X-User-Id": user,
            "Idempotency-Key": key or uuid.uuid4().hex,
            "Authorization": f"Bearer {tok(user, train)}",
        },
    )


async def test_concurrent_http_bookings_on_real_db(
    app_client: tuple[httpx.AsyncClient, object],
    new_train: TrainFactory,
    router: respx.MockRouter,
) -> None:
    mock_dependencies(router)
    c, _ = app_client
    train = await new_train(seats=20)
    responses = await asyncio.gather(*(book(c, train.id, f"u_{i:04d}") for i in range(200)))
    codes = [r.status_code for r in responses]
    assert codes.count(201) == 20
    assert codes.count(409) == 180
    seats = sorted(r.json()["seat_no"] for r in responses if r.status_code == 201)
    assert seats == list(range(1, 21))
    inv = await c.get("/v1/admin/invariants", headers={"X-Admin-Key": "admin-int"})
    report = {t["train_id"]: t for t in inv.json()["trains"]}[train.id]
    assert (report["booked"], report["held"], report["confirmed_bookings"]) == (20, 0, 20)
    listed = await c.get(f"/v1/trains/{train.id}")
    assert listed.json()["seats_left"] == 0


async def test_idempotent_retry_over_http(
    app_client: tuple[httpx.AsyncClient, object],
    new_train: TrainFactory,
    router: respx.MockRouter,
) -> None:
    mock_dependencies(router)
    c, _ = app_client
    train = await new_train(seats=5)
    key = f"retry-{uuid.uuid4().hex}"
    results = await asyncio.gather(*(book(c, train.id, "u_retry", key) for _ in range(10)))
    ok = [r for r in results if r.status_code == 201]
    assert ok, [r.status_code for r in results]
    assert {r.json()["booking_id"] for r in ok} == {ok[0].json()["booking_id"]}
    assert all(r.status_code in (201, 409) for r in results)
    again = await book(c, train.id, "u_retry", key)
    assert again.json()["booking_id"] == ok[0].json()["booking_id"]
    assert (await c.get(f"/v1/trains/{train.id}")).json()["seats_left"] == 4


async def test_payment_failure_releases_seat_over_http(
    app_client: tuple[httpx.AsyncClient, object],
    new_train: TrainFactory,
    router: respx.MockRouter,
) -> None:
    mock_dependencies(router, payment_status="FAILED")
    c, _ = app_client
    train = await new_train(seats=1)
    r = await book(c, train.id, "u_fail")
    assert r.status_code == 402
    assert (await c.get(f"/v1/trains/{train.id}")).json()["seats_left"] == 1


async def test_sweeper_expires_and_reconciles(
    app_client: tuple[httpx.AsyncClient, object],
    new_train: TrainFactory,
    router: respx.MockRouter,
) -> None:
    c, container = app_client
    train = await new_train(seats=3)
    store = container.store  # type: ignore[attr-defined]
    ids = []
    for _ in range(2):
        cmd = ReserveCommand(
            booking_id=uuid.uuid4(), train_id=train.id, user_id="u_sweep", passenger_name="S",
            passenger_age=30, idempotency_key=uuid.uuid4().hex,
            hold_until=datetime.now(UTC) - timedelta(seconds=5),
        )  # fmt: skip
        await store.reserve_seat(cmd)
        ids.append(cmd.booking_id)
    router.get(f"{PAY}/v1/payments/booking:{ids[0]}").mock(
        return_value=httpx.Response(200, json={"payment_id": "p-late", "status": "SUCCEEDED"})
    )
    router.get(f"{PAY}/v1/payments/booking:{ids[1]}").mock(return_value=httpx.Response(404))
    # holds left by other tests in the shared database: unknown to payment-mock
    router.get(url__startswith=f"{PAY}/v1/payments/").mock(return_value=httpx.Response(404))
    settled = await container.sweeper.tick()  # type: ignore[attr-defined]
    assert settled >= 2
    assert (await store.get_booking(ids[0])).status is BookingStatus.CONFIRMED
    assert (await store.get_booking(ids[1])).status is BookingStatus.EXPIRED
    counts = await store.count_by_status(train.id)
    assert (counts.booked, counts.held, counts.available) == (1, 0, 2)
    assert (await c.get("/health/ready")).status_code == 200
