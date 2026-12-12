"""queue_snapshot every 2 s per open/opening train (plan D14)."""

from __future__ import annotations

from tatkal_common.clock import Clock
from tatkal_common.logging import get_logger
from tatkal_contracts.events import LogEvent

from queue_service.domain.ports import QueueStore, TrainCatalog


class QueueReporter:
    def __init__(self, store: QueueStore, catalog: TrainCatalog, clock: Clock) -> None:
        self._store = store
        self._catalog = catalog
        self._clock = clock
        self._log = get_logger(worker="queue_reporter")

    async def tick(self) -> int:
        trains = await self._catalog.open_or_opening(self._clock.now())
        for train in trains:
            self._log.info(
                LogEvent.QUEUE_SNAPSHOT.value,
                train_id=train.id,
                queue_length=await self._store.length(train.id),
                admitted_total=await self._store.admitted_total(train.id),
            )
        return len(trains)
