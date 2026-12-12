"""Simulated payment processing with idempotency per key (plan §4.3 payment-mock, D4b).

Replay semantics: same key + same body -> stored record with ``idempotent_replay``; same key +
different body -> IdempotencyKeyReused. Concurrent first calls race through ``put_if_absent``:
the first writer wins and every caller returns that record.
"""

from __future__ import annotations

import hashlib
import json
import random
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from tatkal_common.clock import Clock
from tatkal_common.logging import get_logger
from tatkal_contracts.events import LogEvent
from tatkal_contracts.payment import ChargeRequest, PaymentStatus

PAYMENT_TTL_S = 24 * 3600
JITTER = 0.2


@dataclass(frozen=True)
class PaymentRecord:
    payment_id: str
    status: PaymentStatus
    request_hash: str
    booking_id: str
    user_id: str
    amount_paise: int
    created_at: str

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def from_json(cls, raw: str | bytes) -> PaymentRecord:
        data: dict[str, Any] = json.loads(raw)
        data["status"] = PaymentStatus(data["status"])
        return cls(**data)


class PaymentStore(Protocol):
    async def put_if_absent(self, key: str, record: PaymentRecord, ttl_s: int) -> PaymentRecord:
        """Store ``record`` unless the key exists; return whichever record is stored."""
        ...

    async def get(self, key: str) -> PaymentRecord | None: ...


class IdempotencyKeyReused(Exception):
    """Same Idempotency-Key with a different request body."""


@dataclass(frozen=True)
class ProcessResult:
    record: PaymentRecord
    replay: bool


def charge_hash(req: ChargeRequest) -> str:
    canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class PaymentProcessor:
    def __init__(
        self,
        store: PaymentStore,
        rng: random.Random,
        sleep: Callable[[float], Awaitable[None]],
        clock: Clock,
        latency_ms: int = 50,
        failure_rate: float = 0.0,
        allow_forced_outcome: bool = False,
        ttl_s: int = PAYMENT_TTL_S,
    ) -> None:
        self._store = store
        self._rng = rng
        self._sleep = sleep
        self._clock = clock
        self._latency_ms = latency_ms
        self._failure_rate = failure_rate
        self._allow_forced = allow_forced_outcome
        self._ttl_s = ttl_s
        self._log = get_logger()

    async def process(
        self, req: ChargeRequest, idempotency_key: str, forced_outcome: str | None = None
    ) -> ProcessResult:
        h = charge_hash(req)
        existing = await self._store.get(idempotency_key)
        if existing is not None:
            return self._replay(existing, h)

        await self._simulate_latency()
        record = PaymentRecord(
            payment_id=f"pay_{uuid.uuid4().hex[:20]}",
            status=self._decide(forced_outcome),
            request_hash=h,
            booking_id=str(req.booking_id),
            user_id=req.user_id,
            amount_paise=req.amount_paise,
            created_at=self._clock.now().isoformat(),
        )
        stored = await self._store.put_if_absent(idempotency_key, record, self._ttl_s)
        if stored.payment_id != record.payment_id:
            return self._replay(stored, h)
        self._log.info(
            LogEvent.PAYMENT_PROCESSED.value,
            payment_id=record.payment_id,
            status=record.status.value,
            booking_id=record.booking_id,
            amount_paise=record.amount_paise,
        )
        return ProcessResult(record, replay=False)

    async def lookup(self, idempotency_key: str) -> PaymentRecord | None:
        return await self._store.get(idempotency_key)

    def _replay(self, record: PaymentRecord, request_hash: str) -> ProcessResult:
        if record.request_hash != request_hash:
            raise IdempotencyKeyReused
        return ProcessResult(record, replay=True)

    def _decide(self, forced_outcome: str | None) -> PaymentStatus:
        if self._allow_forced and forced_outcome in ("fail", "succeed"):
            return PaymentStatus.FAILED if forced_outcome == "fail" else PaymentStatus.SUCCEEDED
        if self._rng.random() < self._failure_rate:
            return PaymentStatus.FAILED
        return PaymentStatus.SUCCEEDED

    async def _simulate_latency(self) -> None:
        if self._latency_ms <= 0:
            return
        factor = self._rng.uniform(1 - JITTER, 1 + JITTER)
        await self._sleep(self._latency_ms * factor / 1000)
