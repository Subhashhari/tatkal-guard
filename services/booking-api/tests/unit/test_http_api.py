"""booking-api HTTP layer over in-memory fakes (plan §6.2 HTTP-level cases)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import structlog
from app_helpers import ADMIN_KEY, client, make_container, token
from booking_api.domain.models import BotVerdict
from conftest import NOW, make_train
from fakes import FakeBotScorer, FakePaymentClient, InMemoryBookingStore
from tatkal_common.clock import FixedClock

pytestmark = pytest.mark.unit

NOW_TS = NOW.timestamp()
WRONG_KEY = "wrong-key-0123456789abcdef0123456789"


def booking_body(train_id: str = "T-1", **kw: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "train_id": train_id,
        "passenger": {"name": "Asha", "age": 34},
        "telemetry": {"form_fill_ms": 25000, "mouse_moves": 100},
    }
    body.update(kw)
    return body


def headers(user: str = "user_1", train_id: str = "T-1", key: str | None = None) -> dict[str, str]:
    return {
        "X-User-Id": user,
        "Idempotency-Key": key or uuid.uuid4().hex,
        "Authorization": f"Bearer {token(user, train_id, now=NOW_TS - 5)}",
        "X-Forwarded-For": "203.0.113.7, 10.0.0.1",
        "User-Agent": "Mozilla/5.0 test",
    }


async def test_book_happy_path_and_get(store: InMemoryBookingStore, clock: FixedClock) -> None:
    async with client(make_container(store, clock)) as c:
        r = await c.post("/v1/bookings", json=booking_body(), headers=headers())
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["status"] == "CONFIRMED"
        assert body["seat_no"] == 1
        got = await c.get(f"/v1/bookings/{body['booking_id']}", headers={"X-User-Id": "user_1"})
        assert got.status_code == 200
        assert got.json()["booking_id"] == body["booking_id"]
        other = await c.get(f"/v1/bookings/{body['booking_id']}", headers={"X-User-Id": "user_2"})
        assert other.status_code == 404
        assert other.json()["error"]["code"] == "BOOKING_NOT_FOUND"


async def test_replay_header_and_identical_body(
    store: InMemoryBookingStore, clock: FixedClock
) -> None:
    h = headers(key="replay-key-1")
    async with client(make_container(store, clock)) as c:
        first = await c.post("/v1/bookings", json=booking_body(), headers=h)
        second = await c.post("/v1/bookings", json=booking_body(), headers=h)
    assert second.status_code == first.status_code == 201
    assert second.json() == first.json()
    assert second.headers["idempotent-replay"] == "true"
    assert len(store.bookings) == 1


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda h: h.pop("Authorization"), "ADMISSION_INVALID"),
        (lambda h: h.update(Authorization="Bearer not-a-jwt"), "ADMISSION_INVALID"),
        (lambda h: h.update(Authorization=f"Bearer {token('user_2', 'T-1')}"), "ADMISSION_INVALID"),
        (lambda h: h.update(Authorization=f"Bearer {token('user_1', 'T-9')}"), "ADMISSION_INVALID"),
        (
            lambda h: h.update(Authorization=f"Bearer {token('user_1', 'T-1', now=NOW_TS - 400)}"),
            "ADMISSION_INVALID",
        ),
        (
            lambda h: h.update(Authorization=f"Bearer {token('user_1', 'T-1', key=WRONG_KEY)}"),
            "ADMISSION_INVALID",
        ),
    ],
)
async def test_invalid_tokens_are_401(
    store: InMemoryBookingStore, clock: FixedClock, mutate: Any, code: str
) -> None:
    h = headers()
    mutate(h)
    async with client(make_container(store, clock)) as c:
        r = await c.post("/v1/bookings", json=booking_body(), headers=h)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == code
    assert store.reserve_calls == 0


async def test_validation_errors_are_400(store: InMemoryBookingStore, clock: FixedClock) -> None:
    async with client(make_container(store, clock)) as c:
        short_key = await c.post("/v1/bookings", json=booking_body(), headers=headers(key="short"))
        bad_user = await c.post("/v1/bookings", json=booking_body(), headers=headers(user="x"))
        bad_age = await c.post(
            "/v1/bookings",
            json=booking_body(passenger={"name": "A", "age": 0}),
            headers=headers(),
        )
    assert {short_key.status_code, bad_user.status_code, bad_age.status_code} == {400}
    assert bad_age.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_not_open_unknown_train_and_bot(
    store: InMemoryBookingStore, clock: FixedClock
) -> None:
    store.add_train(make_train("T-LATE", opens_in_s=120))
    bots = FakeBotScorer(BotVerdict(True, 0.99, 0.5, "m", ("ua_headless",)))
    async with client(make_container(store, clock, bots=bots)) as c:
        late = await c.post(
            "/v1/bookings", json=booking_body("T-LATE"), headers=headers(train_id="T-LATE")
        )
        assert late.status_code == 425
        assert late.json()["error"]["code"] == "BOOKING_NOT_OPEN"
        missing = await c.post(
            "/v1/bookings", json=booking_body("NOPE"), headers=headers(train_id="NOPE")
        )
        assert missing.status_code == 404
        bot = await c.post("/v1/bookings", json=booking_body(), headers=headers())
        assert bot.status_code == 403
        assert bot.json()["error"]["code"] == "BOT_SUSPECTED"
    assert bots.requests[0].client_ip == "203.0.113.7"
    assert bots.requests[0].user_agent == "Mozilla/5.0 test"


async def test_sim_headers_only_when_trusted(
    store: InMemoryBookingStore, clock: FixedClock
) -> None:
    bots = FakeBotScorer()
    payments = FakePaymentClient()
    container = make_container(
        store, clock, payments=payments, bots=bots,
        TRUST_SIM_CLIENT_IP=True, FORWARD_MOCK_HEADERS=True,
    )  # fmt: skip
    h = {**headers(), "X-Sim-Client-Ip": "198.51.100.9", "X-Mock-Outcome": "succeed"}
    async with client(container) as c:
        assert (await c.post("/v1/bookings", json=booking_body(), headers=h)).status_code == 201
    assert bots.requests[0].client_ip == "198.51.100.9"
    assert payments.calls[0][2] == "succeed"

    bots2, payments2 = FakeBotScorer(), FakePaymentClient()
    plain = make_container(store, clock, payments=payments2, bots=bots2)
    async with client(plain) as c:
        await c.post("/v1/bookings", json=booking_body(), headers={**h, "Idempotency-Key": "k" * 9})
    assert bots2.requests[0].client_ip == "203.0.113.7"
    assert payments2.calls[0][2] is None


async def test_payment_outcomes_over_http(store: InMemoryBookingStore, clock: FixedClock) -> None:
    async with client(make_container(store, clock, payments=FakePaymentClient(["fail"]))) as c:
        r = await c.post("/v1/bookings", json=booking_body(), headers=headers())
        assert r.status_code == 402
    async with client(
        make_container(store, clock, payments=FakePaymentClient(["unavailable"]))
    ) as c:
        r = await c.post("/v1/bookings", json=booking_body(), headers=headers())
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "PAYMENT_PENDING"


async def test_sold_out_over_http(store: InMemoryBookingStore, clock: FixedClock) -> None:
    async with client(make_container(store, clock)) as c:
        codes = [
            (await c.post("/v1/bookings", json=booking_body(), headers=headers(user=f"u_{i}")))
            for i in range(4)
        ]
    assert [r.status_code for r in codes] == [201, 201, 201, 409]
    assert codes[3].json()["error"]["code"] == "SOLD_OUT"


async def test_in_progress_has_retry_after(store: InMemoryBookingStore, clock: FixedClock) -> None:
    container = make_container(store, clock)
    h = headers(key="inprog-key-1")
    from booking_api.domain.idempotency import request_hash
    from tatkal_contracts.booking import BookingRequest

    await container.idempotency.begin(
        "user_1", "inprog-key-1", request_hash(BookingRequest.model_validate(booking_body())), NOW
    )
    async with client(container) as c:
        r = await c.post("/v1/bookings", json=booking_body(), headers=h)
    assert r.status_code == 409
    assert r.headers["retry-after"] == "1"
    assert r.json()["error"]["code"] == "REQUEST_IN_PROGRESS"


async def test_chaos_error_rate_one_fails_without_side_effects(
    store: InMemoryBookingStore, clock: FixedClock
) -> None:
    payments = FakePaymentClient()
    container = make_container(store, clock, payments=payments, CHAOS_ERROR_RATE=1.0)
    async with client(container) as c:
        r = await c.post("/v1/bookings", json=booking_body(), headers=headers())
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL"
    assert store.reserve_calls == 0
    assert payments.calls == []
    assert container.idempotency.rows == {}  # type: ignore[attr-defined]


async def test_trains_endpoints(store: InMemoryBookingStore, clock: FixedClock) -> None:
    async with client(make_container(store, clock)) as c:
        listed = await c.get("/v1/trains")
        assert listed.status_code == 200
        assert listed.json()[0]["id"] == "T-1"
        assert listed.json()[0]["seats_left"] == 3
        one = await c.get("/v1/trains/T-1")
        assert one.json()["is_open"] is True
        assert (await c.get("/v1/trains/NOPE")).status_code == 404


async def test_admin_endpoints(store: InMemoryBookingStore, clock: FixedClock) -> None:
    train = {
        "id": "T-ADMIN",
        "name": "Admin Express",
        "journey_date": "2026-12-12",
        "tatkal_opens_at": "2026-12-10T04:30:00+00:00",
        "fare_paise": 99000,
        "total_seats": 5,
    }
    admin = {"X-Admin-Key": ADMIN_KEY}
    async with client(make_container(store, clock)) as c:
        assert (await c.post("/v1/admin/trains", json=train)).status_code == 403
        assert (
            await c.post("/v1/admin/trains", json=train, headers={"X-Admin-Key": "nope"})
        ).status_code == 403
        created = await c.post("/v1/admin/trains", json=train, headers=admin)
        assert created.status_code == 201
        assert created.json()["seats_left"] == 5
        dup = await c.post("/v1/admin/trains", json=train, headers=admin)
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "TRAIN_EXISTS"
        inv = await c.get("/v1/admin/invariants", headers=admin)
        assert inv.json()["ok"] is True
        assert {t["train_id"] for t in inv.json()["trains"]} == {"T-1", "T-ADMIN"}
        reset = await c.post("/v1/admin/trains/T-ADMIN/reset", headers=admin)
        assert reset.status_code == 403  # ALLOW_ADMIN_RESET is false

    async with client(make_container(store, clock, ALLOW_ADMIN_RESET=True)) as c:
        await c.post("/v1/bookings", json=booking_body(), headers=headers())
        assert (await c.post("/v1/admin/trains/T-1/reset", headers=admin)).status_code == 204
        assert (await c.post("/v1/admin/trains/NOPE/reset", headers=admin)).status_code == 404
    assert (await store.count_by_status("T-1")).available == 3


async def test_health_version_and_access_log(
    store: InMemoryBookingStore, clock: FixedClock
) -> None:
    async with client(make_container(store, clock)) as c:
        assert (await c.get("/health/ready")).status_code == 200
        assert (await c.get("/version")).json()["version"] == "unit1"
        with structlog.testing.capture_logs() as logs:
            await c.get("/v1/trains/T-1")
    access = next(e for e in logs if e["event"] == "http_request")
    assert access["path"] == "/v1/trains/{train_id}"


async def test_background_jobs_when_enabled(store: InMemoryBookingStore, clock: FixedClock) -> None:
    assert make_container(store, clock).background() == []
    container = make_container(store, clock, RUN_BACKGROUND=True)
    assert len(container.background()) == 3
    async with client(container) as c:  # lifespan starts and cancels the loops cleanly
        assert (await c.get("/health/live")).status_code == 200


def test_lazy_app(monkeypatch: pytest.MonkeyPatch) -> None:
    import booking_api.main as main

    monkeypatch.setenv("ADMISSION_SIGNING_KEY", "k" * 32)
    assert main.app.title == "booking-api"
    with pytest.raises(AttributeError):
        _ = main.missing  # type: ignore[attr-defined]
