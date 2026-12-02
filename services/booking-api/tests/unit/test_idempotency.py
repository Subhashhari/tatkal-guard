from __future__ import annotations

import uuid

import pytest
from booking_api.domain.errors import (
    AdmissionInvalid,
    BookingNotFound,
    TrainAlreadyExists,
    TrainNotFound,
    error_body,
)
from booking_api.domain.idempotency import DecisionKind, IdempotencyDecision, request_hash
from booking_api.domain.models import Booking, BookingStatus, Train
from conftest import NOW, make_train
from tatkal_contracts.booking import BookingRequest, Passenger
from tatkal_contracts.errors import ErrorCode

pytestmark = pytest.mark.unit


def test_request_hash_is_canonical() -> None:
    a = BookingRequest.model_validate(
        {"train_id": "T-1", "passenger": {"name": "A", "age": 5}, "telemetry": {"mouse_moves": 1}}
    )
    b = BookingRequest.model_validate(
        {"telemetry": {"mouse_moves": 1}, "passenger": {"age": 5, "name": "A"}, "train_id": "T-1"}
    )
    assert request_hash(a) == request_hash(b)
    assert len(request_hash(a)) == 64
    c = BookingRequest(train_id="T-2", passenger=Passenger(name="A", age=5))
    assert request_hash(a) != request_hash(c)


def test_decision_constructors() -> None:
    assert IdempotencyDecision.new().kind is DecisionKind.NEW
    assert IdempotencyDecision.in_progress().kind is DecisionKind.IN_PROGRESS
    assert IdempotencyDecision.mismatch().kind is DecisionKind.MISMATCH
    bid = uuid.uuid4()
    r = IdempotencyDecision.replay(201, {"x": 1}, bid)
    assert (r.kind, r.status_code, r.body, r.booking_id) == (
        DecisionKind.REPLAY,
        201,
        {"x": 1},
        bid,
    )


def test_domain_errors_map_to_codes() -> None:
    assert (AdmissionInvalid().code, AdmissionInvalid().status) == (
        ErrorCode.ADMISSION_INVALID,
        401,
    )
    assert TrainNotFound("X").status == 404
    assert BookingNotFound("b").code is ErrorCode.BOOKING_NOT_FOUND
    assert (TrainAlreadyExists("X").code, TrainAlreadyExists("X").status) == (
        ErrorCode.TRAIN_EXISTS,
        409,
    )
    assert error_body(ErrorCode.SOLD_OUT, "m", request_id="r") == {
        "error": {"code": "SOLD_OUT", "message": "m", "retryable": False, "request_id": "r"}
    }


def test_train_and_booking_projections() -> None:
    train: Train = make_train(opens_in_s=10)
    out = train.to_out(seats_left=2, now=NOW)
    assert out.is_open is False
    assert out.seats_left == 2
    booking = Booking(
        id=uuid.uuid4(),
        train_id="T-1",
        seat_no=7,
        user_id="u_1",
        passenger_name="A",
        passenger_age=30,
        status=BookingStatus.CONFIRMED,
        idempotency_key="k" * 8,
        created_at=NOW,
        updated_at=NOW,
        payment_id="p",
    )
    resp = booking.to_response()
    assert (resp.seat_no, resp.status, resp.payment_id) == (7, BookingStatus.CONFIRMED, "p")
