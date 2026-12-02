"""QueueService: join / status / stats with the rules from plan §4.3."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from tatkal_common.clock import Clock
from tatkal_common.logging import get_logger
from tatkal_contracts.errors import ErrorCode
from tatkal_contracts.events import LogEvent
from tatkal_contracts.queue import QueueState, QueueStats, QueueStatus

from queue_service.domain.ports import (
    Admission,
    QueueStore,
    RateLimiter,
    TokenIssuer,
    TrainCatalog,
    TrainSchedule,
)

JOIN_RATE_WINDOW_S = 10


class QueueError(Exception):
    def __init__(self, code: ErrorCode, status: int, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.code, self.status, self.message, self.retryable = code, status, message, retryable


@dataclass(frozen=True)
class QueuePolicy:
    admit_rate_per_sec: float = 50.0
    preopen_minutes: int = 15
    join_rate_limit_per_ip: int = 20


class QueueService:
    def __init__(
        self,
        store: QueueStore,
        issuer: TokenIssuer,
        catalog: TrainCatalog,
        limiter: RateLimiter,
        clock: Clock,
        policy: QueuePolicy,
    ) -> None:
        self._store = store
        self._issuer = issuer
        self._catalog = catalog
        self._limiter = limiter
        self._clock = clock
        self._policy = policy
        self._log = get_logger()

    async def join(self, train_id: str, user_id: str, client_ip: str) -> QueueStatus:
        now = self._clock.now()
        train = await self._train(train_id)
        if now < train.queue_opens_at(timedelta(minutes=self._policy.preopen_minutes)):
            raise QueueError(
                ErrorCode.QUEUE_NOT_OPEN,
                425,
                f"the queue for {train_id} opens {self._policy.preopen_minutes} min before "
                f"{train.opens_at.isoformat()}",
                retryable=True,
            )
        allowed = await self._limiter.hit(
            f"join:{client_ip}", self._policy.join_rate_limit_per_ip, JOIN_RATE_WINDOW_S
        )
        if not allowed:
            self._log.info(
                LogEvent.QUEUE_RATE_LIMITED.value, train_id=train_id, client_ip=client_ip
            )
            raise QueueError(ErrorCode.RATE_LIMITED, 429, "too many join attempts", retryable=True)

        admission = await self._store.admission(train_id, user_id)
        if admission is not None:
            return self._admitted(admission)
        position = await self._store.join(train_id, user_id)
        if position < 0:  # admitted between our check and the join
            admission = await self._store.admission(train_id, user_id)
            if admission is not None:
                return self._admitted(admission)
        length = await self._store.length(train_id)
        self._log.info(
            LogEvent.QUEUE_JOINED.value,
            train_id=train_id,
            user_id=user_id,
            client_ip=client_ip,
            position=position,
        )
        return self._waiting(train, max(position, 0), length, now)

    async def status(self, train_id: str, user_id: str) -> QueueStatus:
        train = await self._train(train_id)
        admission = await self._store.admission(train_id, user_id)
        if admission is not None:
            return self._admitted(admission)
        position = await self._store.position(train_id, user_id)
        if position is None:
            return QueueStatus(state=QueueState.NOT_IN_QUEUE)
        length = await self._store.length(train_id)
        return self._waiting(train, position, length, self._clock.now())

    async def stats(self, train_id: str) -> QueueStats:
        train = await self._train(train_id)
        return QueueStats(
            queue_length=await self._store.length(train_id),
            admitted_total=await self._store.admitted_total(train_id),
            admit_rate_per_sec=self._policy.admit_rate_per_sec,
            opens_at=train.opens_at,
        )

    async def _train(self, train_id: str) -> TrainSchedule:
        train = await self._catalog.get(train_id)
        if train is None:
            raise QueueError(ErrorCode.TRAIN_NOT_FOUND, 404, f"train {train_id} does not exist")
        return train

    def _admitted(self, admission: Admission) -> QueueStatus:
        return QueueStatus(
            state=QueueState.ADMITTED,
            admission_token=self._issuer.issue(admission),
            expires_at=admission.expires_at,
        )

    def _waiting(
        self, train: TrainSchedule, position: int, length: int, now: datetime
    ) -> QueueStatus:
        wait_open = max((train.opens_at - now).total_seconds(), 0.0)
        eta = wait_open + position / max(self._policy.admit_rate_per_sec, 0.001)
        return QueueStatus(
            state=QueueState.WAITING,
            position=position,
            queue_length=length,
            opens_at=train.opens_at,
            eta_s=math.ceil(eta),
        )
