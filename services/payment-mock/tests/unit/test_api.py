from __future__ import annotations

import uuid

import httpx
import pytest
from fakes import make_container
from payment_mock.main import create_app

pytestmark = pytest.mark.unit


def client(allow_forced: bool = False) -> httpx.AsyncClient:
    app = create_app(make_container(allow_forced=allow_forced))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://pm")


def body(amount: int = 1500, booking: str | None = None) -> dict[str, object]:
    return {"booking_id": booking or str(uuid.uuid4()), "user_id": "user_9", "amount_paise": amount}


async def test_create_and_replay_payment() -> None:
    async with client() as c:
        b = body()
        first = await c.post("/v1/payments", json=b, headers={"Idempotency-Key": "booking:111"})
        assert first.status_code == 201
        assert first.json()["status"] == "SUCCEEDED"
        assert first.json()["idempotent_replay"] is False
        second = await c.post("/v1/payments", json=b, headers={"Idempotency-Key": "booking:111"})
        assert second.status_code == 201
        assert second.json()["payment_id"] == first.json()["payment_id"]
        assert second.json()["idempotent_replay"] is True
        got = await c.get("/v1/payments/booking:111")
        assert got.status_code == 200
        assert got.json()["payment_id"] == first.json()["payment_id"]


async def test_key_reuse_with_different_body_is_422() -> None:
    async with client() as c:
        booking = str(uuid.uuid4())
        h = {"Idempotency-Key": "booking:222"}
        assert (await c.post("/v1/payments", json=body(1, booking), headers=h)).status_code == 201
        r = await c.post("/v1/payments", json=body(2, booking), headers=h)
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


async def test_missing_or_short_key_is_400() -> None:
    async with client() as c:
        assert (await c.post("/v1/payments", json=body())).status_code == 400
        r = await c.post("/v1/payments", json=body(), headers={"Idempotency-Key": "short"})
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_unknown_payment_is_404() -> None:
    async with client() as c:
        r = await c.get("/v1/payments/nope-nope")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize(("allow", "expected"), [(True, "FAILED"), (False, "SUCCEEDED")])
async def test_forced_outcome_header(allow: bool, expected: str) -> None:
    async with client(allow_forced=allow) as c:
        r = await c.post(
            "/v1/payments",
            json=body(),
            headers={"Idempotency-Key": "booking:333", "X-Mock-Outcome": "fail"},
        )
        assert r.json()["status"] == expected


async def test_health_and_version() -> None:
    async with client() as c:
        assert (await c.get("/health/live")).status_code == 200
        ready = await c.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["checks"] == {"redis": True}
        assert (await c.get("/version")).json()["service"] == "payment-mock"


def test_lazy_app_attribute(monkeypatch: pytest.MonkeyPatch) -> None:
    import payment_mock.main as main

    monkeypatch.setenv("VERSION", "lazy1")
    app = main.app
    assert app.version == "lazy1"
    with pytest.raises(AttributeError):
        _ = main.not_there  # type: ignore[attr-defined]
