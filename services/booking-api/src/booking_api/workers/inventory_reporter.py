"""inventory_snapshot every few seconds per open train (plan D14: logs are the metrics)."""

from __future__ import annotations

from datetime import timedelta

from tatkal_common.clock import Clock
from tatkal_common.logging import get_logger
from tatkal_contracts.events import LogEvent

from booking_api.domain.ports import BookingStore

REPORT_BEFORE = timedelta(minutes=15)
REPORT_AFTER = timedelta(hours=6)


class InventoryReporter:
    def __init__(self, store: BookingStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock
        self._log = get_logger(worker="inventory_reporter")

    async def tick(self) -> int:
        now = self._clock.now()
        reported = 0
        for item in await self._store.list_trains():
            train = item.train
            if not (
                train.tatkal_opens_at - REPORT_BEFORE <= now <= train.tatkal_opens_at + REPORT_AFTER
            ):
                continue
            counts = await self._store.count_by_status(train.id)
            self._log.info(
                LogEvent.INVENTORY_SNAPSHOT.value,
                train_id=train.id,
                seats_total=train.total_seats,
                seats_available=counts.available,
                seats_held=counts.held,
                seats_booked=counts.booked,
            )
            reported += 1
        return reported
