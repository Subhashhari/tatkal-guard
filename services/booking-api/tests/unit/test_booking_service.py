"""BookingService.book()/get() against in-memory fakes (plan §6.2, domain-level cases)."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
import structlog
from booking_api.domain.errors import DomainError
from booking_api.domain.models import (
    BookCommand,
    BookingPolicy,
    BookingStatus,
    BotCheckMode,
    BotVerdict,
)
from booking_api.domain.service import BookingService
from conftest import make_train
from fakes import (
    FakeBotScorer,
    FakePaymentClient,
    InMemoryBookingStore,
    InMemoryIdempotencyStore,
    StaticAdmissionVerifier,
)
from tatkal_common.clock import FixedClock
from tatkal_contracts.booking import BookingRequest, Passenger
from tatkal_contracts.bot import Telemetry

pytestmark = pytest.mark.unit

BOT = BotVerdict(True, 0.97, 0.5, "m1", ("ua_headless", "mouse_moves"))


def make_service(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    payments: FakePaymentClient,
    bots: FakeBotScorer,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
    mode: BotCheckMode = BotCheckMode.ENFORCE,
    sim_label_logging: bool = False,
) -> BookingService:
    policy = BookingPolicy(bot_check_mode=mode, hold_ttl_s=300, sim_label_logging=sim_label_logging)
    return BookingService(store, idem, payments, bots, admission, clock, policy)


@pytest.fixture
def svc(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    payments: FakePaymentClient,
    bots: FakeBotScorer,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> BookingService:
    return make_service(store, idem, payments, bots, admission, clock)


def cmd(
    user: str = "user_1",
    key: str | None = None,
    token: str = "ok",
    train_id: str = "T-1",
    name: str = "Asha",
    **kw: Any,
) -> BookCommand:
    return BookCommand(
        user_id=user,
        idempotency_key=key or uuid.uuid4().hex,
        admission_token=token,
        request=BookingRequest(
            train_id=train_id,
            passenger=Passenger(name=name, age=34),
            telemetry=Telemetry(form_fill_ms=20_000, mouse_moves=100),
        ),
        client_ip="10.1.2.3",
        request_id="req-1",
        user_agent="Mozilla/5.0",
        **kw,
    )


def events(logs: list[dict[str, Any]]) -> list[str]:
    return [str(e["event"]) for e in logs]


# ------------------------------------------------------------------ happy path
async def test_happy_path_confirms_and_completes_idempotency(
    svc: BookingService, store: InMemoryBookingStore, idem: InMemoryIdempotencyStore
) -> None:
    c = cmd()
    with structlog.testing.capture_logs() as logs:
        out = await svc.book(c)
    assert out.status_code == 201
    assert out.body["status"] == "CONFIRMED"
    assert out.body["seat_no"] == 1
    assert out.body["payment_id"] == "pay_1"
    booking = store.bookings[out.booking_id]  # type: ignore[index]
    assert booking.status is BookingStatus.CONFIRMED
    assert (await store.count_by_status("T-1")).booked == 1
    row = idem.rows[("user_1", c.idempotency_key)]
    assert row.state == "COMPLETED"
    assert row.status_code == 201
    assert "booking_held" in events(logs)
    confirmed = next(e for e in logs if e["event"] == "booking_confirmed")
    assert confirmed["seats_available"] == 2
    assert confirmed["seats_total"] == 3


async def test_payment_uses_booking_scoped_key_and_fare(
    svc: BookingService, payments: FakePaymentClient
) -> None:
    out = await svc.book(cmd(mock_outcome="succeed"))
    req, key, outcome = payments.calls[0]
    assert key == f"booking:{out.booking_id}"
    assert req.amount_paise == 150_000
    assert outcome == "succeed"


# ------------------------------------------------------------------ sold out
async def test_sold_out_when_no_holds_outstanding(svc: BookingService) -> None:
    for _ in range(3):
        assert (await svc.book(cmd())).status_code == 201
    with structlog.testing.capture_logs() as logs:
        out = await svc.book(cmd())
    assert out.status_code == 409
    assert out.body["error"]["code"] == "SOLD_OUT"
    assert out.body["error"]["retryable"] is False
    assert "booking_sold_out" in events(logs)


async def test_seats_exhausted_when_holds_outstanding(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    bots: FakeBotScorer,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    pending = make_service(store, idem, FakePaymentClient(["unavailable"]), bots, admission, clock)
    for _ in range(3):
        assert (await pending.book(cmd())).status_code == 503
    out = await pending.book(cmd())
    assert out.status_code == 409
    assert out.body["error"]["code"] == "SEATS_EXHAUSTED"
    assert out.body["error"]["retryable"] is True


# ------------------------------------------------------------------ idempotency
async def test_replay_returns_identical_body(
    svc: BookingService, store: InMemoryBookingStore
) -> None:
    c = cmd(key="key-123456")
    first = await svc.book(c)
    with structlog.testing.capture_logs() as logs:
        second = await svc.book(c)
    assert second.replayed
    assert second.status_code == first.status_code
    assert second.body == first.body
    assert len(store.bookings) == 1
    assert "idempotent_replay" in events(logs)


async def test_replay_of_sold_out_response(svc: BookingService) -> None:
    for _ in range(3):
        await svc.book(cmd())
    c = cmd(key="late-key-1")
    first = await svc.book(c)
    second = await svc.book(c)
    assert first.status_code == second.status_code == 409
    assert second.body == first.body


async def test_mismatched_body_is_rejected(svc: BookingService) -> None:
    await svc.book(cmd(key="same-key-1", name="Asha"))
    with pytest.raises(DomainError) as exc:
        await svc.book(cmd(key="same-key-1", name="Ravi"))
    assert exc.value.status == 422
    assert exc.value.code == "IDEMPOTENCY_KEY_REUSED"


async def test_in_progress_returns_409_with_retry_after(
    svc: BookingService, idem: InMemoryIdempotencyStore, clock: FixedClock
) -> None:
    c = cmd(key="inflight-1")
    from booking_api.domain.idempotency import request_hash

    await idem.begin(c.user_id, c.idempotency_key, request_hash(c.request), clock.now())
    with pytest.raises(DomainError) as exc:
        await svc.book(c)
    assert exc.value.status == 409
    assert exc.value.code == "REQUEST_IN_PROGRESS"
    assert exc.value.headers == {"Retry-After": "1"}
    assert exc.value.retryable


async def test_concurrent_identical_requests_create_one_booking(
    svc: BookingService, store: InMemoryBookingStore
) -> None:
    c = cmd(key="dup-key-01")
    results = await asyncio.gather(*(svc.book(c) for _ in range(10)), return_exceptions=True)
    statuses = sorted(r.status_code if not isinstance(r, BaseException) else 409 for r in results)
    assert statuses.count(201) >= 1
    assert len(store.bookings) == 1


async def test_unexpected_error_abandons_idempotency_row(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    bots: FakeBotScorer,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    broken = make_service(store, idem, FakePaymentClient(["error"]), bots, admission, clock)
    c = cmd(key="boom-key-1")
    with pytest.raises(RuntimeError):
        await broken.book(c)
    assert idem.abandoned == [("user_1", "boom-key-1")]
    assert ("user_1", "boom-key-1") not in idem.rows


# ------------------------------------------------------------------ bot checks
async def test_bot_enforce_blocks_and_holds_no_seat(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    payments: FakePaymentClient,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    svc = make_service(
        store, idem, payments, FakeBotScorer(BOT), admission, clock, sim_label_logging=True
    )
    with structlog.testing.capture_logs() as logs:
        out = await svc.book(cmd(sim_actor="naive_bot"))
    assert out.status_code == 403
    assert out.body["error"]["code"] == "BOT_SUSPECTED"
    assert store.reserve_calls == 0
    assert payments.calls == []
    blocked = next(e for e in logs if e["event"] == "bot_blocked")
    assert blocked["reasons"] == ["ua_headless", "mouse_moves"]
    assert blocked["sim_actor"] == "naive_bot"
    # stored for replay
    assert idem.rows[("user_1", next(iter(idem.rows))[1])].status_code == 403


async def test_bot_shadow_mode_books_anyway(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    payments: FakePaymentClient,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    svc = make_service(
        store, idem, payments, FakeBotScorer(BOT), admission, clock, mode=BotCheckMode.SHADOW
    )
    with structlog.testing.capture_logs() as logs:
        out = await svc.book(cmd(sim_actor="naive_bot"))
    assert out.status_code == 201
    scored = next(e for e in logs if e["event"] == "bot_scored")
    assert scored["is_bot"] is True
    assert "sim_actor" not in scored  # SIM_LABEL_LOGGING off
    assert "bot_blocked" not in events(logs)


async def test_bot_unavailable_fails_open(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    payments: FakePaymentClient,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    svc = make_service(store, idem, payments, FakeBotScorer(unavailable=True), admission, clock)
    with structlog.testing.capture_logs() as logs:
        out = await svc.book(cmd())
    assert out.status_code == 201
    assert "bot_check_unavailable" in events(logs)


async def test_bot_mode_off_skips_detector(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    payments: FakePaymentClient,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    bots = FakeBotScorer(BOT)
    svc = make_service(store, idem, payments, bots, admission, clock, mode=BotCheckMode.OFF)
    assert (await svc.book(cmd())).status_code == 201
    assert bots.requests == []


async def test_bot_request_carries_telemetry_and_admission_age(
    svc: BookingService, bots: FakeBotScorer
) -> None:
    await svc.book(cmd())
    req = bots.requests[0]
    assert req.client_ip == "10.1.2.3"
    assert req.user_agent == "Mozilla/5.0"
    assert req.admission_age_ms == 5000
    assert req.telemetry.mouse_moves == 100


# ------------------------------------------------------------------ payments
async def test_payment_failed_releases_seat(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    bots: FakeBotScorer,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    svc = make_service(store, idem, FakePaymentClient(["fail"]), bots, admission, clock)
    with structlog.testing.capture_logs() as logs:
        out = await svc.book(cmd())
    assert out.status_code == 402
    assert out.body["error"]["code"] == "PAYMENT_FAILED"
    assert store.bookings[out.booking_id].status is BookingStatus.FAILED  # type: ignore[index]
    counts = await store.count_by_status("T-1")
    assert (counts.available, counts.held) == (3, 0)
    assert "booking_failed" in events(logs)


async def test_payment_unavailable_leaves_pending(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    bots: FakeBotScorer,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    svc = make_service(store, idem, FakePaymentClient(["unavailable"]), bots, admission, clock)
    out = await svc.book(cmd())
    assert out.status_code == 503
    assert out.body["error"]["code"] == "PAYMENT_PENDING"
    assert out.body["error"]["retryable"] is True
    assert store.bookings[out.booking_id].status is BookingStatus.PENDING_PAYMENT  # type: ignore[index]
    assert (await store.count_by_status("T-1")).held == 1


# ------------------------------------------------------------------ preconditions
async def test_before_opens_at_returns_425(
    store: InMemoryBookingStore, svc: BookingService, idem: InMemoryIdempotencyStore
) -> None:
    store.add_train(make_train("T-LATER", opens_in_s=60))
    with pytest.raises(DomainError) as exc:
        await svc.book(cmd(train_id="T-LATER"))
    assert exc.value.status == 425
    assert exc.value.code == "BOOKING_NOT_OPEN"
    assert idem.rows == {}


async def test_invalid_admission_token_returns_401(
    svc: BookingService, idem: InMemoryIdempotencyStore
) -> None:
    with pytest.raises(DomainError) as exc:
        await svc.book(cmd(token="forged"))
    assert exc.value.status == 401
    assert exc.value.code == "ADMISSION_INVALID"
    assert idem.rows == {}


async def test_unknown_train_returns_404(svc: BookingService) -> None:
    with pytest.raises(DomainError) as exc:
        await svc.book(cmd(train_id="NOPE"))
    assert exc.value.status == 404
    assert exc.value.code == "TRAIN_NOT_FOUND"


# ------------------------------------------------------------------ get
async def test_get_only_returns_own_booking(svc: BookingService) -> None:
    out = await svc.book(cmd(user="owner_1"))
    assert out.booking_id is not None
    booking = await svc.get(out.booking_id, "owner_1")
    assert booking.status is BookingStatus.CONFIRMED
    with pytest.raises(DomainError) as exc:
        await svc.get(out.booking_id, "someone_else")
    assert exc.value.status == 404
    with pytest.raises(DomainError):
        await svc.get(uuid.uuid4(), "owner_1")


# ------------------------------------------------------------------ concurrency
async def test_many_concurrent_bookings_never_oversell(
    store: InMemoryBookingStore,
    idem: InMemoryIdempotencyStore,
    payments: FakePaymentClient,
    bots: FakeBotScorer,
    admission: StaticAdmissionVerifier,
    clock: FixedClock,
) -> None:
    store.add_train(make_train("T-BIG", seats=10))
    svc = make_service(store, idem, payments, bots, admission, clock)
    outs = await asyncio.gather(
        *(svc.book(cmd(user=f"u_{i:03d}", train_id="T-BIG")) for i in range(50))
    )
    ok = [o for o in outs if o.status_code == 201]
    assert len(ok) == 10
    assert sorted(o.body["seat_no"] for o in ok) == list(range(1, 11))
    assert all(o.body["error"]["code"] == "SOLD_OUT" for o in outs if o.status_code == 409)
    report = await store.invariants()
    assert all(t.is_ok() for t in report)
