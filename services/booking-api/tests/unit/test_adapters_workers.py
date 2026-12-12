"""HTTP adapters (respx), JWT verifier and background workers."""

from __future__ import annotations

import uuid
from datetime import timedelta

import httpx
import pytest
import respx
import structlog
from app_helpers import SIGNING_KEY, token
from booking_api.adapters.admission_jwt import JwtAdmissionVerifier
from booking_api.adapters.bot_http import HttpBotScorer
from booking_api.adapters.payment_http import HttpPaymentClient, PaymentRejected
from booking_api.domain.errors import AdmissionInvalid, PaymentUnavailable
from booking_api.domain.models import BookingStatus, ReserveCommand
from booking_api.workers.hold_sweeper import HoldSweeper
from booking_api.workers.inventory_reporter import InventoryReporter
from conftest import NOW, make_train
from fakes import FakePaymentClient, InMemoryBookingStore
from tatkal_common.clock import FixedClock
from tatkal_contracts.bot import BotScoreRequest
from tatkal_contracts.payment import ChargeRequest, PaymentStatus

pytestmark = pytest.mark.unit

PAY = "http://payment-mock:8003"
BOT = "http://bot-detector:8002"


async def _no_sleep(_: float) -> None:
    return None


def charge() -> ChargeRequest:
    return ChargeRequest(booking_id=uuid.uuid4(), user_id="user_1", amount_paise=100)


# ------------------------------------------------------------------ payment client
@respx.mock
async def test_payment_retries_with_same_key_then_succeeds() -> None:
    route = respx.post(f"{PAY}/v1/payments").mock(
        side_effect=[
            httpx.ConnectTimeout("slow"),
            httpx.Response(503),
            httpx.Response(201, json={"payment_id": "p1", "status": "SUCCEEDED"}),
        ]
    )
    async with httpx.AsyncClient() as http:
        client = HttpPaymentClient(http, PAY, max_attempts=3, sleep=_no_sleep)
        result = await client.charge(charge(), "booking:abc", mock_outcome="succeed")
    assert result.status is PaymentStatus.SUCCEEDED
    assert route.call_count == 3
    keys = {call.request.headers["idempotency-key"] for call in route.calls}
    assert keys == {"booking:abc"}
    assert route.calls[0].request.headers["x-mock-outcome"] == "succeed"


@respx.mock
async def test_payment_unavailable_after_attempts() -> None:
    respx.post(f"{PAY}/v1/payments").mock(side_effect=httpx.ReadTimeout("x"))
    async with httpx.AsyncClient() as http:
        client = HttpPaymentClient(http, PAY, max_attempts=2, sleep=_no_sleep)
        with pytest.raises(PaymentUnavailable):
            await client.charge(charge(), "booking:x")


@respx.mock
async def test_payment_4xx_is_not_retried() -> None:
    route = respx.post(f"{PAY}/v1/payments").mock(return_value=httpx.Response(422))
    async with httpx.AsyncClient() as http:
        with pytest.raises(PaymentRejected):
            await HttpPaymentClient(http, PAY, sleep=_no_sleep).charge(charge(), "booking:y")
    assert route.call_count == 1


@respx.mock
async def test_payment_lookup() -> None:
    respx.get(f"{PAY}/v1/payments/booking:1").mock(
        return_value=httpx.Response(200, json={"payment_id": "p9", "status": "FAILED"})
    )
    respx.get(f"{PAY}/v1/payments/booking:2").mock(return_value=httpx.Response(404))
    respx.get(f"{PAY}/v1/payments/booking:3").mock(return_value=httpx.Response(500))
    respx.get(f"{PAY}/v1/payments/booking:4").mock(side_effect=httpx.ConnectError("down"))
    async with httpx.AsyncClient() as http:
        client = HttpPaymentClient(http, PAY)
        found = await client.lookup("booking:1")
        assert found is not None and found.status is PaymentStatus.FAILED
        assert await client.lookup("booking:2") is None
        for key in ("booking:3", "booking:4"):
            with pytest.raises(PaymentUnavailable):
                await client.lookup(key)


# ------------------------------------------------------------------ bot scorer
def score_req() -> BotScoreRequest:
    return BotScoreRequest(request_id="r", user_id="user_1", client_ip="1.1.1.1", train_id="T")


@respx.mock
async def test_bot_scorer_maps_response() -> None:
    respx.post(f"{BOT}/v1/score").mock(
        return_value=httpx.Response(
            200,
            json={
                "bot_probability": 0.9,
                "is_bot": True,
                "threshold": 0.5,
                "model_version": "m1",
                "reasons": ["ua_headless"],
            },
        )
    )
    async with httpx.AsyncClient() as http:
        verdict = await HttpBotScorer(http, BOT).score(score_req())
    assert verdict is not None
    assert (verdict.is_bot, verdict.model_version, verdict.reasons) == (
        True,
        "m1",
        ("ua_headless",),
    )


@pytest.mark.parametrize(
    "response",
    [httpx.ReadTimeout("slow"), httpx.Response(503), httpx.Response(200, json={"bad": 1})],
)
@respx.mock
async def test_bot_scorer_fails_open(response: object) -> None:
    route = respx.post(f"{BOT}/v1/score")
    if isinstance(response, Exception):
        route.mock(side_effect=response)
    else:
        route.mock(return_value=response)
    async with httpx.AsyncClient() as http:
        assert await HttpBotScorer(http, BOT, timeout_ms=100).score(score_req()) is None


# ------------------------------------------------------------------ JWT verifier
def test_jwt_verifier_accepts_valid_and_leeway() -> None:
    v = JwtAdmissionVerifier(SIGNING_KEY)
    claims = v.verify(token("user_1", "T-1", now=NOW.timestamp() - 302), "T-1", "user_1", NOW)
    assert claims.sub == "user_1"  # expired 2 s ago, inside the 5 s leeway
    with pytest.raises(AdmissionInvalid, match="expired"):
        v.verify(token("user_1", "T-1", now=NOW.timestamp() - 310), "T-1", "user_1", NOW)
    with pytest.raises(AdmissionInvalid):
        v.verify(token("user_1", "T-1", iss="someone-else"), "T-1", "user_1", NOW)
    with pytest.raises(ValueError):
        JwtAdmissionVerifier("")


# ------------------------------------------------------------------ workers
async def test_sweeper_confirms_paid_and_expires_unpaid(clock: FixedClock) -> None:
    store = InMemoryBookingStore(clock)
    store.add_train(make_train("T-S", seats=3))
    payments = FakePaymentClient()
    ids = []
    for _ in range(3):
        cmd = ReserveCommand(
            booking_id=uuid.uuid4(), train_id="T-S", user_id="u_1", passenger_name="A",
            passenger_age=30, idempotency_key=uuid.uuid4().hex,
            hold_until=NOW - timedelta(seconds=1),
        )  # fmt: skip
        await store.reserve_seat(cmd)
        ids.append(cmd.booking_id)
    await payments.charge(charge(), f"booking:{ids[0]}")  # paid but never confirmed
    payments.script = ["unavailable"]

    class FlakyLookup(FakePaymentClient):
        async def lookup(self, idempotency_key: str):  # type: ignore[no-untyped-def]
            if idempotency_key == f"booking:{ids[2]}":
                raise PaymentUnavailable("down")
            return payments.records.get(idempotency_key)

    sweeper = HoldSweeper(store, FlakyLookup(), clock)
    with structlog.testing.capture_logs() as logs:
        settled = await sweeper.tick()
    assert settled == 2
    assert store.bookings[ids[0]].status is BookingStatus.CONFIRMED
    assert store.bookings[ids[1]].status is BookingStatus.EXPIRED
    assert store.bookings[ids[2]].status is BookingStatus.PENDING_PAYMENT
    events = [e["event"] for e in logs]
    assert {"payment_reconciled", "hold_expired", "sweeper_payment_lookup_failed"} <= set(events)


async def test_inventory_reporter_only_reports_relevant_trains(clock: FixedClock) -> None:
    store = InMemoryBookingStore(clock)
    store.add_train(make_train("T-NOW", seats=4))
    store.add_train(make_train("T-SOON", seats=4, opens_in_s=600))
    store.add_train(make_train("T-FAR", seats=4, opens_in_s=86400))
    store.add_train(make_train("T-OLD", seats=4, opens_in_s=-86400))
    with structlog.testing.capture_logs() as logs:
        assert await InventoryReporter(store, clock).tick() == 2
    snaps = {e["train_id"]: e for e in logs if e["event"] == "inventory_snapshot"}
    assert set(snaps) == {"T-NOW", "T-SOON"}
    assert snaps["T-NOW"]["seats_available"] == 4
    assert snaps["T-NOW"]["seats_total"] == 4
