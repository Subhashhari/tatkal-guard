"""Admitter: admit floor(rate * elapsed + carry) users per open train per tick (plan §4.3).

Runs only on the leader. The carry-over and last tick time live in Redis, so a new leader
continues where the old one stopped. Elapsed time is capped at one second, so a leadership gap
never releases a burst.
"""

from __future__ import annotations

import math

from tatkal_common.clock import Clock
from tatkal_common.logging import get_logger
from tatkal_contracts.events import LogEvent

from queue_service.domain.ports import AdmitState, QueueStore, TrainCatalog

MAX_ELAPSED_S = 1.0


class Admitter:
    def __init__(
        self,
        store: QueueStore,
        catalog: TrainCatalog,
        clock: Clock,
        rate_per_sec: float,
        ttl_s: int,
    ) -> None:
        self._store = store
        self._catalog = catalog
        self._clock = clock
        self._rate = rate_per_sec
        self._ttl = ttl_s
        self._log = get_logger(worker="admitter")

    async def tick(self) -> int:
        now = self._clock.now()
        total = 0
        for train in await self._catalog.open_or_opening(now):
            if now < train.opens_at:
                continue  # waiting room is open, admission is not
            state = await self._store.load_admit_state(train.id)
            elapsed = 0.0
            if state.last_tick is not None:
                elapsed = min(max((now - state.last_tick).total_seconds(), 0.0), MAX_ELAPSED_S)
            budget = state.carry + self._rate * elapsed
            n = math.floor(budget)
            admitted = await self._store.admit(train.id, n, self._ttl, now) if n > 0 else []
            # Don't bank unused budget while the queue is empty.
            carry = budget - n if len(admitted) == n else 0.0
            await self._store.save_admit_state(train.id, AdmitState(last_tick=now, carry=carry))
            if admitted:
                self._log.info(
                    LogEvent.QUEUE_ADMITTED.value, train_id=train.id, count=len(admitted)
                )
            total += len(admitted)
        return total
