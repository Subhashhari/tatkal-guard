"""Redis PaymentStore: ``pay:{idempotency_key}`` with SET NX EX (plan §5.3)."""

from __future__ import annotations

from typing import Any

from payment_mock.domain.processor import PaymentRecord


class RedisPaymentStore:
    def __init__(self, redis: Any) -> None:
        self._redis = redis

    @staticmethod
    def key(idempotency_key: str) -> str:
        return f"pay:{idempotency_key}"

    async def put_if_absent(self, key: str, record: PaymentRecord, ttl_s: int) -> PaymentRecord:
        created = await self._redis.set(self.key(key), record.to_json(), nx=True, ex=ttl_s)
        if created:
            return record
        existing = await self.get(key)
        if existing is None:  # expired between SET NX and GET; store ours
            await self._redis.set(self.key(key), record.to_json(), ex=ttl_s)
            return record
        return existing

    async def get(self, key: str) -> PaymentRecord | None:
        raw = await self._redis.get(self.key(key))
        return PaymentRecord.from_json(raw) if raw is not None else None
