"""In-memory test doubles for every booking-api port (plan §4.4)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from booking_api.domain.errors import AdmissionInvalid, PaymentUnavailable, TrainAlreadyExists
from booking_api.domain.idempotency import IDEMPOTENCY_LOCK_S, IdempotencyDecision
from booking_api.domain.models import (
    Booking,
    BookingStatus,
    BotVerdict,
    ChargeResult,
    CreateTrain,
    ReserveCommand,
    SeatCounts,
    SeatHold,
    Train,
    TrainWithAvailability,
)
from tatkal_common.clock import Clock, FixedClock
from tatkal_contracts.booking import TrainInvariant
from tatkal_contracts.bot import BotScoreRequest
from tatkal_contracts.payment import ChargeRequest, PaymentStatus
from tatkal_contracts.queue import ADMISSION_ISSUER, AdmissionClaims


@dataclass
class _Seat:
    status: str = "AVAILABLE"
    booking_id: UUID | None = None
    held_until: datetime | None = None


class InMemoryBookingStore:
    """Simulates the atomic reserve statement with an asyncio.Lock."""

    def __init__(self, clock: Clock | None = None) -> None:
        self.clock = clock or FixedClock()
        self.trains: dict[str, Train] = {}
        self.seats: dict[str, dict[int, _Seat]] = {}
        self.bookings: dict[UUID, Booking] = {}
        self._lock = asyncio.Lock()
        self.reserve_calls = 0

    def add_train(self, train: Train) -> Train:
        self.trains[train.id] = train
        self.seats[train.id] = {n: _Seat() for n in range(1, train.total_seats + 1)}
        return train

    async def get_train(self, train_id: str) -> Train | None:
        return self.trains.get(train_id)

    async def list_trains(self) -> list[TrainWithAvailability]:
        return [
            TrainWithAvailability(t, (await self.count_by_status(t.id)).available)
            for t in sorted(self.trains.values(), key=lambda t: t.tatkal_opens_at)
        ]

    async def create_train(self, cmd: CreateTrain) -> Train:
        if cmd.id in self.trains:
            raise TrainAlreadyExists(cmd.id)
        return self.add_train(
            Train(
                id=cmd.id,
                name=cmd.name,
                journey_date=cmd.journey_date,
                tatkal_opens_at=cmd.tatkal_opens_at,
                fare_paise=cmd.fare_paise,
                total_seats=cmd.total_seats,
            )
        )

    async def reserve_seat(self, cmd: ReserveCommand) -> SeatHold | None:
        self.reserve_calls += 1
        async with self._lock:
            await asyncio.sleep(0)  # yield inside the critical section to expose races
            for seat_no, seat in sorted(self.seats.get(cmd.train_id, {}).items()):
                if seat.status == "AVAILABLE":
                    seat.status, seat.booking_id, seat.held_until = (
                        "HELD",
                        cmd.booking_id,
                        cmd.hold_until,
                    )
                    now = self.clock.now()
                    self.bookings[cmd.booking_id] = Booking(
                        id=cmd.booking_id,
                        train_id=cmd.train_id,
                        seat_no=seat_no,
                        user_id=cmd.user_id,
                        passenger_name=cmd.passenger_name,
                        passenger_age=cmd.passenger_age,
                        status=BookingStatus.PENDING_PAYMENT,
                        idempotency_key=cmd.idempotency_key,
                        created_at=now,
                        updated_at=now,
                    )
                    return SeatHold(cmd.booking_id, cmd.train_id, seat_no)
        return None

    async def count_by_status(self, train_id: str) -> SeatCounts:
        seats = self.seats.get(train_id, {}).values()
        return SeatCounts(
            available=sum(1 for s in seats if s.status == "AVAILABLE"),
            held=sum(1 for s in seats if s.status == "HELD"),
            booked=sum(1 for s in seats if s.status == "BOOKED"),
        )

    async def confirm(self, booking_id: UUID, payment_id: str) -> Booking:
        b = self.bookings[booking_id]
        if b.status in (BookingStatus.PENDING_PAYMENT, BookingStatus.CONFIRMED):
            b = replace(b, status=BookingStatus.CONFIRMED, payment_id=payment_id)
            self.bookings[booking_id] = b
            seat = self.seats[b.train_id][b.seat_no]
            if seat.booking_id == booking_id:
                seat.status, seat.held_until = "BOOKED", None
        return b

    async def fail_and_release(self, booking_id: UUID, reason: str) -> Booking:
        b = self.bookings[booking_id]
        if b.status is BookingStatus.PENDING_PAYMENT:
            status = BookingStatus.EXPIRED if reason == "hold_expired" else BookingStatus.FAILED
            b = replace(b, status=status, failure_reason=reason)
            self.bookings[booking_id] = b
            seat = self.seats[b.train_id][b.seat_no]
            if seat.booking_id == booking_id and seat.status == "HELD":
                seat.status, seat.booking_id, seat.held_until = "AVAILABLE", None, None
        return b

    async def get_booking(self, booking_id: UUID) -> Booking | None:
        return self.bookings.get(booking_id)

    async def expired_holds(self, now: datetime, limit: int) -> list[Booking]:
        expired = []
        for train_id, seats in self.seats.items():
            for seat in seats.values():
                if seat.status == "HELD" and seat.held_until and seat.held_until < now:
                    assert seat.booking_id is not None
                    expired.append(self.bookings[seat.booking_id])
            del train_id
        return expired[:limit]

    async def invariants(self) -> list[TrainInvariant]:
        result = []
        for train in self.trains.values():
            counts = await self.count_by_status(train.id)
            active: dict[int, int] = {}
            confirmed = 0
            for b in self.bookings.values():
                if b.train_id != train.id:
                    continue
                if b.status in (BookingStatus.PENDING_PAYMENT, BookingStatus.CONFIRMED):
                    active[b.seat_no] = active.get(b.seat_no, 0) + 1
                if b.status is BookingStatus.CONFIRMED:
                    confirmed += 1
            result.append(
                TrainInvariant(
                    train_id=train.id,
                    total_seats=train.total_seats,
                    available=counts.available,
                    held=counts.held,
                    booked=counts.booked,
                    confirmed_bookings=confirmed,
                    oversold=counts.booked + counts.held > train.total_seats,
                    duplicate_seat_assignments=sum(1 for n in active.values() if n > 1),
                    orphan_holds=0,
                    confirmed_without_booked_seat=0,
                )
            )
        return result

    async def reset_train(self, train_id: str) -> None:
        train = self.trains[train_id]
        self.bookings = {k: v for k, v in self.bookings.items() if v.train_id != train_id}
        self.add_train(train)


@dataclass
class _IdemRow:
    request_hash: str
    state: str
    locked_until: datetime
    status_code: int | None = None
    body: dict[str, Any] | None = None
    booking_id: UUID | None = None


class InMemoryIdempotencyStore:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], _IdemRow] = {}
        self.abandoned: list[tuple[str, str]] = []

    async def begin(
        self, user_id: str, key: str, request_hash: str, now: datetime
    ) -> IdempotencyDecision:
        from datetime import timedelta

        lock_until = now + timedelta(seconds=IDEMPOTENCY_LOCK_S)
        row = self.rows.get((user_id, key))
        if row is None:
            self.rows[(user_id, key)] = _IdemRow(request_hash, "IN_PROGRESS", lock_until)
            return IdempotencyDecision.new()
        if row.request_hash != request_hash:
            return IdempotencyDecision.mismatch()
        if row.state == "COMPLETED":
            assert row.status_code is not None
            return IdempotencyDecision.replay(row.status_code, row.body or {}, row.booking_id)
        if row.locked_until < now:
            row.locked_until = lock_until
            return IdempotencyDecision.new()
        return IdempotencyDecision.in_progress()

    async def complete(
        self,
        user_id: str,
        key: str,
        status_code: int,
        body: dict[str, Any],
        booking_id: UUID | None,
    ) -> None:
        row = self.rows[(user_id, key)]
        row.state, row.status_code, row.body, row.booking_id = (
            "COMPLETED",
            status_code,
            body,
            booking_id,
        )

    async def abandon(self, user_id: str, key: str) -> None:
        self.abandoned.append((user_id, key))
        self.rows.pop((user_id, key), None)


class FakePaymentClient:
    """Scripted outcomes: each item is 'succeed', 'fail' or 'unavailable'; the last repeats."""

    def __init__(self, script: Iterable[str] = ("succeed",)) -> None:
        self.script = list(script)
        self.calls: list[tuple[ChargeRequest, str, str | None]] = []
        self.records: dict[str, ChargeResult] = {}

    async def charge(
        self, req: ChargeRequest, idempotency_key: str, mock_outcome: str | None = None
    ) -> ChargeResult:
        self.calls.append((req, idempotency_key, mock_outcome))
        step = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if step == "unavailable":
            raise PaymentUnavailable("payment-mock unreachable")
        if step == "error":
            raise RuntimeError("unexpected payment client bug")
        status = PaymentStatus.SUCCEEDED if step == "succeed" else PaymentStatus.FAILED
        result = self.records.setdefault(
            idempotency_key, ChargeResult(status, f"pay_{len(self.records) + 1}")
        )
        return result

    async def lookup(self, idempotency_key: str) -> ChargeResult | None:
        return self.records.get(idempotency_key)


class FakeBotScorer:
    def __init__(self, verdict: BotVerdict | None = None, unavailable: bool = False) -> None:
        self.verdict = verdict or BotVerdict(False, 0.05, 0.5, "test-model")
        self.unavailable = unavailable
        self.requests: list[BotScoreRequest] = []

    async def score(self, req: BotScoreRequest) -> BotVerdict | None:
        self.requests.append(req)
        return None if self.unavailable else self.verdict


class StaticAdmissionVerifier:
    """Accepts tokens of the form 'ok' (claims for the given user/train) and rejects others."""

    def __init__(self, iat: int = 0) -> None:
        self.iat = iat

    def verify(self, token: str, train_id: str, user_id: str, now: datetime) -> AdmissionClaims:
        if token != "ok":
            raise AdmissionInvalid()
        iat = self.iat or int(now.timestamp()) - 5
        return AdmissionClaims(
            iss=ADMISSION_ISSUER, sub=user_id, train_id=train_id, jti="j", iat=iat, exp=iat + 300
        )
