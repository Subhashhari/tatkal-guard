"""BookingService: the booking orchestration from plan §4.3, implemented step by step.

1. verify admission token                      -> 401 ADMISSION_INVALID (not stored)
2. train exists and is open                    -> 404 / 425 (not stored)
3. idempotency begin                           -> replay / 409 in progress / 422 mismatch
4. bot check (fail-open)                       -> 403 BOT_SUSPECTED in enforce mode (stored)
5. atomic seat hold                            -> 409 SOLD_OUT / SEATS_EXHAUSTED (stored)
6. charge with key booking:{id}
7. confirm (201) / fail and release (402) / leave pending (503)  (all stored)
8. unexpected exception                        -> abandon idempotency row, re-raise
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any
from uuid import UUID

from tatkal_common.clock import Clock
from tatkal_common.logging import get_logger
from tatkal_contracts.bot import BotScoreRequest
from tatkal_contracts.errors import ErrorCode
from tatkal_contracts.events import LogEvent
from tatkal_contracts.payment import ChargeRequest, PaymentStatus
from tatkal_contracts.queue import AdmissionClaims

from booking_api.domain.errors import (
    BookingNotFound,
    DomainError,
    PaymentUnavailable,
    TrainNotFound,
    error_body,
)
from booking_api.domain.idempotency import DecisionKind, request_hash
from booking_api.domain.models import (
    BookCommand,
    Booking,
    BookingOutcome,
    BookingPolicy,
    BotCheckMode,
    ReserveCommand,
    SeatHold,
    Train,
)
from booking_api.domain.ports import (
    AdmissionVerifier,
    BookingStore,
    BotScorer,
    IdempotencyStore,
    PaymentClient,
)


class BookingService:
    def __init__(
        self,
        store: BookingStore,
        idempotency: IdempotencyStore,
        payments: PaymentClient,
        bots: BotScorer,
        admission: AdmissionVerifier,
        clock: Clock,
        settings: BookingPolicy,
    ) -> None:
        self._store = store
        self._idem = idempotency
        self._payments = payments
        self._bots = bots
        self._admission = admission
        self._clock = clock
        self._policy = settings
        self._log = get_logger()

    # ------------------------------------------------------------------ public API
    async def book(self, cmd: BookCommand) -> BookingOutcome:
        now = self._clock.now()
        train_id = cmd.request.train_id
        log = self._log.bind(train_id=train_id, user_id=cmd.user_id, request_id=cmd.request_id)

        # 1. admission
        claims = self._admission.verify(cmd.admission_token, train_id, cmd.user_id, now)

        # 2. train exists and booking is open
        train = await self._store.get_train(train_id)
        if train is None:
            raise TrainNotFound(train_id)
        if not train.is_open(now):
            raise DomainError(
                ErrorCode.BOOKING_NOT_OPEN,
                425,
                f"booking for {train_id} opens at {train.tatkal_opens_at.isoformat()}",
                retryable=True,
            )

        # 3. idempotency
        decision = await self._idem.begin(
            cmd.user_id, cmd.idempotency_key, request_hash(cmd.request), now
        )
        if decision.kind is DecisionKind.REPLAY:
            log.info(LogEvent.IDEMPOTENT_REPLAY.value, idempotency_key=cmd.idempotency_key)
            return BookingOutcome(
                status_code=decision.status_code or 200,
                body=decision.body,
                booking_id=decision.booking_id,
                replayed=True,
            )
        if decision.kind is DecisionKind.IN_PROGRESS:
            raise DomainError(
                ErrorCode.REQUEST_IN_PROGRESS,
                409,
                "a request with this Idempotency-Key is still being processed",
                retryable=True,
                headers={"Retry-After": "1"},
            )
        if decision.kind is DecisionKind.MISMATCH:
            raise DomainError(
                ErrorCode.IDEMPOTENCY_KEY_REUSED,
                422,
                "Idempotency-Key was already used with a different request body",
            )

        try:
            outcome = await self._book_new(cmd, train, claims, log)
        except Exception:
            # 8. never leave an IN_PROGRESS row behind on unexpected failure
            await self._idem.abandon(cmd.user_id, cmd.idempotency_key)
            raise
        await self._idem.complete(
            cmd.user_id, cmd.idempotency_key, outcome.status_code, outcome.body, outcome.booking_id
        )
        return outcome

    async def get(self, booking_id: UUID, user_id: str) -> Booking:
        booking = await self._store.get_booking(booking_id)
        if booking is None or booking.user_id != user_id:
            raise BookingNotFound(booking_id)
        return booking

    # ------------------------------------------------------------------ steps 4-7
    async def _book_new(
        self, cmd: BookCommand, train: Train, claims: AdmissionClaims, log: Any
    ) -> BookingOutcome:
        blocked = await self._bot_check(cmd, claims, log)
        if blocked is not None:
            return blocked

        booking_id = uuid.uuid4()
        hold = await self._store.reserve_seat(
            ReserveCommand(
                booking_id=booking_id,
                train_id=train.id,
                user_id=cmd.user_id,
                passenger_name=cmd.request.passenger.name,
                passenger_age=cmd.request.passenger.age,
                idempotency_key=cmd.idempotency_key,
                hold_until=self._clock.now() + timedelta(seconds=self._policy.hold_ttl_s),
            )
        )
        if hold is None:
            return await self._sold_out(cmd, train, log)

        log = log.bind(booking_id=str(hold.booking_id), seat_no=hold.seat_no)
        log.info(LogEvent.BOOKING_HELD.value)
        return await self._pay_and_settle(cmd, train, hold, log)

    async def _bot_check(
        self, cmd: BookCommand, claims: AdmissionClaims, log: Any
    ) -> BookingOutcome | None:
        if self._policy.bot_check_mode is BotCheckMode.OFF:
            return None
        now_ms = int(self._clock.now().timestamp() * 1000)
        verdict = await self._bots.score(
            BotScoreRequest(
                request_id=cmd.request_id,
                user_id=cmd.user_id,
                client_ip=cmd.client_ip,
                user_agent=cmd.user_agent,
                train_id=cmd.request.train_id,
                admission_age_ms=max(now_ms - claims.iat * 1000, 0),
                telemetry=cmd.request.telemetry,
            )
        )
        if verdict is None:
            log.warning(LogEvent.BOT_CHECK_UNAVAILABLE.value)
            return None
        extra: dict[str, Any] = {}
        if self._policy.sim_label_logging and cmd.sim_actor:
            extra["sim_actor"] = cmd.sim_actor
        log.info(
            LogEvent.BOT_SCORED.value,
            is_bot=verdict.is_bot,
            bot_probability=round(verdict.probability, 4),
            model_version=verdict.model_version,
            mode=self._policy.bot_check_mode.value,
            client_ip=cmd.client_ip,
            **extra,
        )
        if not verdict.is_bot or self._policy.bot_check_mode is BotCheckMode.SHADOW:
            return None
        log.info(
            LogEvent.BOT_BLOCKED.value,
            bot_probability=round(verdict.probability, 4),
            reasons=list(verdict.reasons),
            model_version=verdict.model_version,
            client_ip=cmd.client_ip,
            **extra,
        )
        return BookingOutcome(
            status_code=403,
            body=error_body(
                ErrorCode.BOT_SUSPECTED,
                "request looks automated",
                request_id=cmd.request_id,
            ),
        )

    async def _sold_out(self, cmd: BookCommand, train: Train, log: Any) -> BookingOutcome:
        counts = await self._store.count_by_status(train.id)
        if counts.held > 0:
            code, retryable = ErrorCode.SEATS_EXHAUSTED, True
            message = f"no seats free on {train.id} right now; {counts.held} still on hold"
        else:
            code, retryable = ErrorCode.SOLD_OUT, False
            message = f"No seats remain on train {train.id}"
        log.info(
            LogEvent.BOOKING_SOLD_OUT.value,
            code=code.value,
            seats_held=counts.held,
            seats_booked=counts.booked,
        )
        return BookingOutcome(
            status_code=409,
            body=error_body(code, message, retryable=retryable, request_id=cmd.request_id),
        )

    async def _pay_and_settle(
        self, cmd: BookCommand, train: Train, hold: SeatHold, log: Any
    ) -> BookingOutcome:
        charge = ChargeRequest(
            booking_id=hold.booking_id, user_id=cmd.user_id, amount_paise=train.fare_paise
        )
        try:
            result = await self._payments.charge(
                charge, f"booking:{hold.booking_id}", mock_outcome=cmd.mock_outcome
            )
        except PaymentUnavailable:
            log.warning(LogEvent.BOOKING_FAILED.value, reason="payment_unavailable", pending=True)
            return BookingOutcome(
                status_code=503,
                body=error_body(
                    ErrorCode.PAYMENT_PENDING,
                    f"payment for booking {hold.booking_id} is pending; "
                    f"check GET /v1/bookings/{hold.booking_id}",
                    retryable=True,
                    request_id=cmd.request_id,
                ),
                booking_id=hold.booking_id,
            )

        if result.status is PaymentStatus.SUCCEEDED:
            booking = await self._store.confirm(hold.booking_id, result.payment_id)
            counts = await self._store.count_by_status(train.id)
            log.info(
                LogEvent.BOOKING_CONFIRMED.value,
                payment_id=result.payment_id,
                seats_total=train.total_seats,
                seats_available=counts.available,
                seats_held=counts.held,
                seats_booked=counts.booked,
            )
            return BookingOutcome(
                status_code=201,
                body=booking.to_response().model_dump(mode="json"),
                booking_id=booking.id,
            )

        await self._store.fail_and_release(hold.booking_id, "payment_failed")
        log.info(LogEvent.BOOKING_FAILED.value, reason="payment_failed")
        return BookingOutcome(
            status_code=402,
            body=error_body(
                ErrorCode.PAYMENT_FAILED, "payment was declined", request_id=cmd.request_id
            ),
            booking_id=hold.booking_id,
        )
