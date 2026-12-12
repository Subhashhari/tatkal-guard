"""Simulator unit tests: identities, headers and the flow state machine against respx."""

from __future__ import annotations

from typing import Any

import httpx
import numpy as np
import pytest
import respx
from tatkal_behavior import Profile
from tatkal_sim.flows import BOOKING, QUEUE, BookingFlow, Outcome, State
from tatkal_sim.identity import NAIVE_BOT_IP_POOL, new_identity

pytestmark = pytest.mark.unit

BASE = "http://sim.test"


class HttpxAdapter:
    """The Http port over a plain httpx.Client (Locust's HttpSession is used in production)."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.calls: list[tuple[str, str, dict[str, str], Any]] = []

    def request(
        self, method: str, path: str, *, name: str, headers: dict[str, str], json: Any = None
    ) -> tuple[int, dict[str, Any]]:
        self.calls.append((method, path, headers, json))
        r = self.client.request(method, path, headers=headers, json=json)
        try:
            body = r.json()
        except ValueError:
            body = {}
        return r.status_code, body


def rng(seed: int = 1) -> np.random.Generator:
    return np.random.default_rng(seed)


def test_identities_per_profile() -> None:
    r = rng()
    humans = {new_identity(Profile.HUMAN, r).client_ip for _ in range(200)}
    assert len(humans) > 190  # practically unique per human
    naive = {new_identity(Profile.NAIVE_BOT, r).client_ip for _ in range(200)}
    assert len(naive) <= NAIVE_BOT_IP_POOL
    ident = new_identity(Profile.STEALTH_BOT, r)
    assert ident.user_id.startswith("steal_")
    assert new_identity(Profile.HUMAN, rng(5)) == new_identity(Profile.HUMAN, rng(5))


def test_headers() -> None:
    ident = new_identity(Profile.HUMAN, rng(2))
    h = ident.headers()
    assert h["X-User-Id"] == ident.user_id
    assert h["X-Sim-Client-Ip"] == ident.client_ip
    assert h["X-Sim-Actor"] == "human"
    assert "Mozilla" in h["User-Agent"]
    no_ua = new_identity(Profile.NAIVE_BOT, rng(2))
    object.__setattr__(no_ua, "user_agent", None)
    assert "User-Agent" not in no_ua.headers()


def run(flow: BookingFlow, http: HttpxAdapter, max_steps: int = 20) -> None:
    for _ in range(max_steps):
        if flow.done:
            return
        flow.step(http)


@respx.mock(base_url=BASE)
def test_happy_path_join_poll_book(respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{QUEUE}/T-1/join").respond(202, json={"state": "WAITING", "position": 3})
    respx_mock.get(f"{QUEUE}/T-1/status").mock(
        side_effect=[
            httpx.Response(202, json={"state": "WAITING", "position": 1}),
            httpx.Response(200, json={"state": "ADMITTED", "admission_token": "tok"}),
        ]
    )
    book = respx_mock.post(f"{BOOKING}/bookings").respond(201, json={"seat_no": 4})
    flow = BookingFlow(new_identity(Profile.HUMAN, rng()), "T-1", rng())
    with httpx.Client(base_url=BASE) as client:
        http = HttpxAdapter(client)
        waits = [flow.step(http) for _ in range(3)]
        assert flow.state is State.BOOK
        assert all(1.0 <= w <= 3.0 for w in waits)
        flow.step(http)
    assert flow.outcome is Outcome.CONFIRMED
    sent = book.calls[0].request
    assert sent.headers["authorization"] == "Bearer tok"
    assert sent.headers["x-sim-actor"] == "human"
    assert b'"telemetry"' in sent.content


@respx.mock(base_url=BASE)
def test_retry_keeps_idempotency_key_then_sold_out(respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{QUEUE}/T-2/join").respond(
        200, json={"state": "ADMITTED", "admission_token": "t"}
    )
    book = respx_mock.post(f"{BOOKING}/bookings").mock(
        side_effect=[
            httpx.Response(409, json={"error": {"code": "SEATS_EXHAUSTED", "retryable": True}}),
            httpx.Response(409, json={"error": {"code": "SOLD_OUT", "retryable": False}}),
        ]
    )
    flow = BookingFlow(new_identity(Profile.STEALTH_BOT, rng()), "T-2", rng())
    with httpx.Client(base_url=BASE) as client:
        run(flow, HttpxAdapter(client))
    assert flow.outcome is Outcome.SOLD_OUT
    keys = {c.request.headers["idempotency-key"] for c in book.calls}
    assert len(keys) == 1
    # same key => same body, or booking-api answers 422 IDEMPOTENCY_KEY_REUSED
    bodies = {c.request.content for c in book.calls}
    assert len(book.calls) == 2 and len(bodies) == 1


@respx.mock(base_url=BASE)
def test_naive_bot_sends_no_telemetry_and_gets_blocked(respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{QUEUE}/T-3/join").respond(
        200, json={"state": "ADMITTED", "admission_token": "t"}
    )
    book = respx_mock.post(f"{BOOKING}/bookings").respond(
        403, json={"error": {"code": "BOT_SUSPECTED", "retryable": False}}
    )
    flow = BookingFlow(new_identity(Profile.NAIVE_BOT, rng()), "T-3", rng())
    with httpx.Client(base_url=BASE) as client:
        run(flow, HttpxAdapter(client))
    assert flow.outcome is Outcome.BOT_BLOCKED
    assert b"telemetry" not in book.calls[0].request.content


@pytest.mark.parametrize(
    ("status", "body", "outcome"),
    [
        (429, {"error": {"code": "RATE_LIMITED"}}, Outcome.RATE_LIMITED),
        (425, {"error": {"code": "QUEUE_NOT_OPEN"}}, Outcome.NOT_OPEN),
        (500, {}, Outcome.ERROR),
    ],
)
@respx.mock(base_url=BASE)
def test_join_failures(
    respx_mock: respx.MockRouter, status: int, body: dict[str, Any], outcome: Outcome
) -> None:
    respx_mock.post(f"{QUEUE}/T-4/join").respond(status, json=body)
    flow = BookingFlow(new_identity(Profile.HUMAN, rng()), "T-4", rng())
    with httpx.Client(base_url=BASE) as client:
        run(flow, HttpxAdapter(client))
    assert flow.outcome is outcome


@pytest.mark.parametrize(
    ("status", "body", "outcome"),
    [
        (402, {"error": {"code": "PAYMENT_FAILED"}}, Outcome.PAYMENT_FAILED),
        (503, {"error": {"code": "PAYMENT_PENDING", "retryable": True}}, Outcome.ERROR),
        (409, {"error": {"code": "REQUEST_IN_PROGRESS", "retryable": True}}, Outcome.SOLD_OUT),
    ],
)
@respx.mock(base_url=BASE)
def test_booking_outcomes(
    respx_mock: respx.MockRouter, status: int, body: dict[str, Any], outcome: Outcome
) -> None:
    respx_mock.post(f"{QUEUE}/T-5/join").respond(
        200, json={"state": "ADMITTED", "admission_token": "t"}
    )
    book = respx_mock.post(f"{BOOKING}/bookings").respond(status, json=body)
    flow = BookingFlow(new_identity(Profile.HUMAN, rng()), "T-5", rng())
    with httpx.Client(base_url=BASE) as client:
        run(flow, HttpxAdapter(client))
    assert flow.outcome is outcome
    expected_calls = 3 if body.get("error", {}).get("retryable") else 1
    assert book.call_count == expected_calls


@respx.mock(base_url=BASE)
def test_requeue_when_admission_lost_and_poll_cap(respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{QUEUE}/T-6/join").respond(202, json={"state": "WAITING", "position": 9})
    respx_mock.get(f"{QUEUE}/T-6/status").respond(200, json={"state": "NOT_IN_QUEUE"})
    flow = BookingFlow(new_identity(Profile.HUMAN, rng()), "T-6", rng())
    with httpx.Client(base_url=BASE) as client:
        http = HttpxAdapter(client)
        flow.step(http)  # join -> poll
        flow.step(http)  # NOT_IN_QUEUE -> join again
        assert flow.state is State.JOIN
        flow.state, flow.polls = State.POLL, 10_000
        flow.step(http)
    assert flow.outcome is Outcome.GAVE_UP
    assert flow.step(http) == 0.0  # done flows do nothing
