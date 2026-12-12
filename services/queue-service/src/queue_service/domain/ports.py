"""Queue domain value objects and ports (plan §4.3 queue-service)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol


@dataclass(frozen=True)
class Admission:
    train_id: str
    user_id: str
    jti: str
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class TrainSchedule:
    id: str
    opens_at: datetime

    def queue_opens_at(self, preopen: timedelta) -> datetime:
        return self.opens_at - preopen


@dataclass(frozen=True)
class AdmitState:
    """Fractional admission carry-over persisted per train (admit_carry:{train_id})."""

    last_tick: datetime | None
    carry: float


class QueueStore(Protocol):
    async def join(self, train_id: str, user_id: str) -> int:
        """0-based position (FIFO by Redis server time); idempotent; -1 if already admitted."""
        ...

    async def position(self, train_id: str, user_id: str) -> int | None: ...
    async def length(self, train_id: str) -> int: ...
    async def admit(self, train_id: str, n: int, ttl_s: int, now: datetime) -> list[Admission]: ...
    async def admission(self, train_id: str, user_id: str) -> Admission | None: ...
    async def admitted_total(self, train_id: str) -> int: ...
    async def load_admit_state(self, train_id: str) -> AdmitState: ...
    async def save_admit_state(self, train_id: str, state: AdmitState) -> None: ...


class TokenIssuer(Protocol):
    def issue(self, admission: Admission) -> str: ...


class TrainCatalog(Protocol):
    async def get(self, train_id: str) -> TrainSchedule | None: ...
    async def open_or_opening(self, now: datetime) -> list[TrainSchedule]: ...


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_s: int) -> bool:
        """False means the caller is over the limit."""
        ...
