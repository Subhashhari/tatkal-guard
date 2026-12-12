"""Booking domain value objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from tatkal_contracts.booking import (
    BookingRequest,
    BookingResponse,
    BookingStatus,
    CreateTrainRequest,
    TrainOut,
)
from tatkal_contracts.payment import PaymentStatus

CreateTrain = CreateTrainRequest

__all__ = [
    "BookCommand",
    "Booking",
    "BookingOutcome",
    "BookingPolicy",
    "BookingStatus",
    "BotCheckMode",
    "BotVerdict",
    "ChargeResult",
    "CreateTrain",
    "ReserveCommand",
    "SeatCounts",
    "SeatHold",
    "Train",
    "TrainWithAvailability",
]


class BotCheckMode(StrEnum):
    ENFORCE = "enforce"
    SHADOW = "shadow"
    OFF = "off"


@dataclass(frozen=True)
class BookingPolicy:
    """The subset of BookingSettings the domain needs (keeps pydantic-settings out of domain)."""

    bot_check_mode: BotCheckMode = BotCheckMode.ENFORCE
    hold_ttl_s: int = 300
    sim_label_logging: bool = False


@dataclass(frozen=True)
class Train:
    id: str
    name: str
    journey_date: date
    tatkal_opens_at: datetime
    fare_paise: int
    total_seats: int

    def is_open(self, now: datetime) -> bool:
        return now >= self.tatkal_opens_at

    def to_out(self, seats_left: int, now: datetime) -> TrainOut:
        return TrainOut(
            id=self.id,
            name=self.name,
            journey_date=self.journey_date,
            tatkal_opens_at=self.tatkal_opens_at,
            fare_paise=self.fare_paise,
            total_seats=self.total_seats,
            seats_left=seats_left,
            is_open=self.is_open(now),
        )


@dataclass(frozen=True)
class SeatCounts:
    available: int
    held: int
    booked: int


@dataclass(frozen=True)
class TrainWithAvailability:
    train: Train
    seats_left: int


@dataclass(frozen=True)
class Booking:
    id: UUID
    train_id: str
    seat_no: int
    user_id: str
    passenger_name: str
    passenger_age: int
    status: BookingStatus
    idempotency_key: str
    created_at: datetime
    updated_at: datetime
    payment_id: str | None = None
    failure_reason: str | None = None

    def to_response(self) -> BookingResponse:
        return BookingResponse(
            booking_id=self.id,
            train_id=self.train_id,
            seat_no=self.seat_no,
            status=self.status,
            payment_id=self.payment_id,
            created_at=self.created_at,
        )


@dataclass(frozen=True)
class ReserveCommand:
    booking_id: UUID
    train_id: str
    user_id: str
    passenger_name: str
    passenger_age: int
    idempotency_key: str
    hold_until: datetime


@dataclass(frozen=True)
class SeatHold:
    booking_id: UUID
    train_id: str
    seat_no: int


@dataclass(frozen=True)
class BookCommand:
    user_id: str
    idempotency_key: str
    admission_token: str
    request: BookingRequest
    client_ip: str
    request_id: str
    user_agent: str | None = None
    sim_actor: str | None = None
    mock_outcome: str | None = None


@dataclass(frozen=True)
class BookingOutcome:
    """An HTTP-shaped result that is stored for idempotent replay."""

    status_code: int
    body: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)
    booking_id: UUID | None = None
    replayed: bool = False


@dataclass(frozen=True)
class BotVerdict:
    is_bot: bool
    probability: float
    threshold: float
    model_version: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChargeResult:
    status: PaymentStatus
    payment_id: str
