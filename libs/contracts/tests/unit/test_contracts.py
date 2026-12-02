from __future__ import annotations

import re
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError
from tatkal_contracts.booking import (
    BookingRequest,
    BookingResponse,
    BookingStatus,
    CreateTrainRequest,
    InvariantReport,
    Passenger,
    TrainInvariant,
)
from tatkal_contracts.bot import BotScoreRequest, BotScoreResponse, Telemetry
from tatkal_contracts.errors import ErrorBody, ErrorCode, ErrorEnvelope
from tatkal_contracts.events import LogEvent
from tatkal_contracts.payment import ChargeRequest, ChargeResponse, PaymentStatus
from tatkal_contracts.queue import QueueState, QueueStatus
from tatkal_contracts.types import IdempotencyKey, UserId

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("age", "valid"), [(0, False), (1, True), (125, True), (126, False)])
def test_passenger_age_boundaries(age: int, valid: bool) -> None:
    if valid:
        assert Passenger(name="Asha", age=age).age == age
    else:
        with pytest.raises(ValidationError):
            Passenger(name="Asha", age=age)


@pytest.mark.parametrize(("length", "valid"), [(7, False), (8, True), (128, True), (129, False)])
def test_idempotency_key_length_boundaries(length: int, valid: bool) -> None:
    adapter = TypeAdapter(IdempotencyKey)
    if valid:
        assert adapter.validate_python("k" * length)
    else:
        with pytest.raises(ValidationError):
            adapter.validate_python("k" * length)


@pytest.mark.parametrize(
    ("user_id", "valid"),
    [("ab", False), ("abc", True), ("u" * 64, True), ("u" * 65, False), ("bad id", False)],
)
def test_user_id_pattern(user_id: str, valid: bool) -> None:
    adapter = TypeAdapter(UserId)
    if valid:
        assert adapter.validate_python(user_id) == user_id
    else:
        with pytest.raises(ValidationError):
            adapter.validate_python(user_id)


def test_passenger_name_bounds() -> None:
    with pytest.raises(ValidationError):
        Passenger(name="", age=30)
    with pytest.raises(ValidationError):
        Passenger(name="x" * 101, age=30)
    assert Passenger(name="x" * 100, age=30)


def test_booking_request_defaults_and_extra_forbidden() -> None:
    req = BookingRequest.model_validate({"train_id": "T-1", "passenger": {"name": "A", "age": 3}})
    assert req.telemetry == Telemetry()
    with pytest.raises(ValidationError):
        BookingRequest.model_validate(
            {"train_id": "T-1", "passenger": {"name": "A", "age": 3}, "seat_no": 5}
        )


def test_telemetry_rejects_negative_and_ignores_unknown() -> None:
    with pytest.raises(ValidationError):
        Telemetry(form_fill_ms=-1)
    t = Telemetry.model_validate({"mouse_moves": 3, "unknown": 1})
    assert t.mouse_moves == 3


def test_create_train_requires_aware_datetime_and_seat_bounds() -> None:
    base = {
        "id": "12951-20261210",
        "name": "Rajdhani",
        "journey_date": date(2026, 12, 10),
        "tatkal_opens_at": datetime(2026, 12, 9, 4, 30, tzinfo=UTC),
        "fare_paise": 150000,
        "total_seats": 100,
    }
    assert CreateTrainRequest.model_validate(base).total_seats == 100
    with pytest.raises(ValidationError):
        CreateTrainRequest.model_validate({**base, "tatkal_opens_at": datetime(2026, 12, 9)})
    for seats in (0, 5001):
        with pytest.raises(ValidationError):
            CreateTrainRequest.model_validate({**base, "total_seats": seats})


def _inv(**overrides: object) -> TrainInvariant:
    data: dict[str, object] = {
        "train_id": "T",
        "total_seats": 10,
        "available": 5,
        "held": 1,
        "booked": 4,
        "confirmed_bookings": 4,
        "oversold": False,
        "duplicate_seat_assignments": 0,
        "orphan_holds": 0,
        "confirmed_without_booked_seat": 0,
    }
    data.update(overrides)
    return TrainInvariant.model_validate(data)


def test_invariant_report_ok_only_when_every_train_clean() -> None:
    assert InvariantReport.from_trains([_inv(), _inv(train_id="U")]).ok
    assert InvariantReport.from_trains([]).ok
    for bad in (
        {"oversold": True},
        {"duplicate_seat_assignments": 1},
        {"orphan_holds": 2},
        {"confirmed_without_booked_seat": 1},
    ):
        assert not InvariantReport.from_trains([_inv(), _inv(**bad)]).ok


def test_error_envelope_shape() -> None:
    env = ErrorEnvelope(
        error=ErrorBody(code=ErrorCode.SOLD_OUT, message="none left", request_id="r1")
    )
    assert env.model_dump(mode="json") == {
        "error": {
            "code": "SOLD_OUT",
            "message": "none left",
            "retryable": False,
            "request_id": "r1",
        }
    }


def test_log_events_match_plan() -> None:
    expected = {
        "http_request", "heartbeat", "queue_joined", "queue_admitted", "queue_rate_limited",
        "queue_snapshot", "booking_held", "booking_confirmed", "booking_sold_out",
        "booking_failed", "booking_rejected", "idempotent_replay", "hold_expired",
        "payment_reconciled", "payment_processed", "bot_scored", "bot_blocked",
        "bot_check_unavailable", "model_loaded", "inventory_snapshot", "prescale_applied",
        "release_deployed", "release_verified", "release_verification_failed",
        "rollback_triggered", "model_promoted", "model_rejected",
    }  # fmt: skip
    assert {e.value for e in LogEvent} == expected
    assert all(re.fullmatch(r"[a-z_]+", e.value) for e in LogEvent)


def test_payment_and_bot_and_queue_models() -> None:
    charge = ChargeRequest(booking_id=uuid4(), user_id="user_1", amount_paise=100)
    assert charge.amount_paise == 100
    with pytest.raises(ValidationError):
        ChargeRequest(booking_id=uuid4(), user_id="user_1", amount_paise=0)
    resp = ChargeResponse(payment_id="p1", status=PaymentStatus.SUCCEEDED)
    assert resp.idempotent_replay is False

    score_req = BotScoreRequest(request_id="r", user_id="usr", client_ip="1.2.3.4", train_id="T")
    assert score_req.telemetry == Telemetry()
    with pytest.raises(ValidationError):
        BotScoreResponse(
            bot_probability=1.5, is_bot=True, threshold=0.5, model_version="x", reasons=[]
        )

    waiting = QueueStatus(state=QueueState.WAITING, position=3, queue_length=10)
    assert waiting.model_dump(exclude_none=True) == {
        "state": "WAITING",
        "position": 3,
        "queue_length": 10,
    }


def test_booking_response_status_enum() -> None:
    resp = BookingResponse(
        booking_id=uuid4(),
        train_id="T",
        seat_no=1,
        status=BookingStatus.CONFIRMED,
        created_at=datetime.now(UTC),
    )
    assert resp.model_dump(mode="json")["status"] == "CONFIRMED"
