"""Booking-api contracts: trains, bookings, invariants (plan §5.5)."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from tatkal_contracts.bot import Telemetry
from tatkal_contracts.types import TrainId


class BookingStatus(StrEnum):
    PENDING_PAYMENT = "PENDING_PAYMENT"
    CONFIRMED = "CONFIRMED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"


class Passenger(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    age: int = Field(ge=1, le=125)


class BookingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    train_id: TrainId
    passenger: Passenger
    telemetry: Telemetry = Field(default_factory=Telemetry)


class BookingResponse(BaseModel):
    booking_id: UUID
    train_id: str
    seat_no: int
    status: BookingStatus
    payment_id: str | None = None
    created_at: datetime


class TrainOut(BaseModel):
    id: str
    name: str
    journey_date: date
    tatkal_opens_at: datetime
    fare_paise: int
    total_seats: int
    seats_left: int
    is_open: bool


class CreateTrainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: TrainId
    name: str = Field(min_length=1, max_length=100)
    journey_date: date
    tatkal_opens_at: AwareDatetime
    fare_paise: int = Field(gt=0)
    total_seats: int = Field(ge=1, le=5000)


class TrainInvariant(BaseModel):
    train_id: str
    total_seats: int
    available: int
    held: int
    booked: int
    confirmed_bookings: int
    oversold: bool
    duplicate_seat_assignments: int
    orphan_holds: int
    confirmed_without_booked_seat: int

    def is_ok(self) -> bool:
        return not (
            self.oversold
            or self.duplicate_seat_assignments
            or self.orphan_holds
            or self.confirmed_without_booked_seat
        )


class InvariantReport(BaseModel):
    ok: bool
    trains: list[TrainInvariant]

    @classmethod
    def from_trains(cls, trains: list[TrainInvariant]) -> InvariantReport:
        return cls(ok=all(t.is_ok() for t in trains), trains=trains)
