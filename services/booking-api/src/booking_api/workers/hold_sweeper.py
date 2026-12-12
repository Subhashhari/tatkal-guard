"""Expire stale holds and reconcile PENDING_PAYMENT bookings with payment-mock (plan §4.3)."""

from __future__ import annotations

from tatkal_common.clock import Clock
from tatkal_common.logging import get_logger
from tatkal_contracts.events import LogEvent
from tatkal_contracts.payment import PaymentStatus

from booking_api.domain.errors import PaymentUnavailable
from booking_api.domain.ports import BookingStore, PaymentClient


class HoldSweeper:
    def __init__(
        self, store: BookingStore, payments: PaymentClient, clock: Clock, batch: int = 100
    ) -> None:
        self._store = store
        self._payments = payments
        self._clock = clock
        self._batch = batch
        self._log = get_logger(worker="hold_sweeper")

    async def tick(self) -> int:
        """Returns how many holds were settled (confirmed or released)."""
        settled = 0
        for booking in await self._store.expired_holds(self._clock.now(), self._batch):
            log = self._log.bind(booking_id=str(booking.id), train_id=booking.train_id)
            try:
                charge = await self._payments.lookup(f"booking:{booking.id}")
            except PaymentUnavailable:
                log.warning("sweeper_payment_lookup_failed")
                continue
            if charge is not None and charge.status is PaymentStatus.SUCCEEDED:
                await self._store.confirm(booking.id, charge.payment_id)
                log.info(LogEvent.PAYMENT_RECONCILED.value, payment_id=charge.payment_id)
            else:
                await self._store.fail_and_release(booking.id, "hold_expired")
                log.info(LogEvent.HOLD_EXPIRED.value, seat_no=booking.seat_no)
            settled += 1
        return settled
