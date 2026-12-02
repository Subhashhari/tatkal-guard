"""Ports (Protocols) the booking domain depends on. Adapters implement them (plan §4.3)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from tatkal_contracts.booking import TrainInvariant
from tatkal_contracts.bot import BotScoreRequest
from tatkal_contracts.payment import ChargeRequest
from tatkal_contracts.queue import AdmissionClaims

from booking_api.domain.idempotency import IdempotencyDecision
from booking_api.domain.models import (
    Booking,
    BotVerdict,
    ChargeResult,
    CreateTrain,
    ReserveCommand,
    SeatCounts,
    SeatHold,
    Train,
    TrainWithAvailability,
)


class BookingStore(Protocol):
    async def get_train(self, train_id: str) -> Train | None: ...
    async def list_trains(self) -> list[TrainWithAvailability]: ...
    async def create_train(self, cmd: CreateTrain) -> Train:
        """Insert the train and ``total_seats`` AVAILABLE seats. Raises TrainAlreadyExists."""
        ...

    async def reserve_seat(self, cmd: ReserveCommand) -> SeatHold | None:
        """Atomically hold the lowest AVAILABLE seat. None means no AVAILABLE seat."""
        ...

    async def count_by_status(self, train_id: str) -> SeatCounts: ...
    async def confirm(self, booking_id: UUID, payment_id: str) -> Booking:
        """Idempotent: confirming a CONFIRMED booking returns it unchanged."""
        ...

    async def fail_and_release(self, booking_id: UUID, reason: str) -> Booking:
        """Idempotent. reason 'hold_expired' sets EXPIRED, anything else FAILED."""
        ...

    async def get_booking(self, booking_id: UUID) -> Booking | None: ...
    async def expired_holds(self, now: datetime, limit: int) -> list[Booking]: ...
    async def invariants(self) -> list[TrainInvariant]: ...
    async def reset_train(self, train_id: str) -> None: ...


class IdempotencyStore(Protocol):
    async def begin(
        self, user_id: str, key: str, request_hash: str, now: datetime
    ) -> IdempotencyDecision: ...

    async def complete(
        self,
        user_id: str,
        key: str,
        status_code: int,
        body: dict[str, Any],
        booking_id: UUID | None,
    ) -> None: ...

    async def abandon(self, user_id: str, key: str) -> None: ...


class PaymentClient(Protocol):
    async def charge(
        self, req: ChargeRequest, idempotency_key: str, mock_outcome: str | None = None
    ) -> ChargeResult:
        """Raises PaymentUnavailable after retries are exhausted."""
        ...

    async def lookup(self, idempotency_key: str) -> ChargeResult | None: ...


class BotScorer(Protocol):
    async def score(self, req: BotScoreRequest) -> BotVerdict | None:
        """None means the detector is unavailable (fail-open)."""
        ...


class AdmissionVerifier(Protocol):
    def verify(self, token: str, train_id: str, user_id: str, now: datetime) -> AdmissionClaims:
        """Raises AdmissionInvalid."""
        ...
