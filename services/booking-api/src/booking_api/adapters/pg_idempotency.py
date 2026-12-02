"""PostgreSQL IdempotencyStore (plan §5.2 "Idempotency begin")."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from booking_api.domain.idempotency import IDEMPOTENCY_LOCK_S, IdempotencyDecision

INSERT_SQL = text(
    """
INSERT INTO idempotency_keys (user_id, key, request_hash, state, locked_until)
VALUES (:user_id, :key, :hash, 'IN_PROGRESS', :locked_until)
ON CONFLICT (user_id, key) DO NOTHING
RETURNING 1
"""
)
SELECT_SQL = text(
    """
SELECT request_hash, state, response_code, response_body, booking_id, locked_until
  FROM idempotency_keys WHERE user_id = :user_id AND key = :key
   FOR UPDATE
"""
)
TAKEOVER_SQL = text(
    "UPDATE idempotency_keys SET locked_until = :locked_until"
    " WHERE user_id = :user_id AND key = :key"
)
COMPLETE_SQL = text(
    """
UPDATE idempotency_keys
   SET state = 'COMPLETED', response_code = :code, response_body = CAST(:body AS JSONB),
       booking_id = :booking_id
 WHERE user_id = :user_id AND key = :key
"""
)
ABANDON_SQL = text(
    "DELETE FROM idempotency_keys WHERE user_id = :user_id AND key = :key AND state = 'IN_PROGRESS'"
)


class PgIdempotencyStore:
    def __init__(self, engine: AsyncEngine, lock_s: int = IDEMPOTENCY_LOCK_S) -> None:
        self._engine = engine
        self._lock = timedelta(seconds=lock_s)

    async def begin(
        self, user_id: str, key: str, request_hash: str, now: datetime
    ) -> IdempotencyDecision:
        ids = {"user_id": user_id, "key": key}
        async with self._engine.begin() as conn:
            inserted = (
                await conn.execute(
                    INSERT_SQL, {**ids, "hash": request_hash, "locked_until": now + self._lock}
                )
            ).first()
            if inserted is not None:
                return IdempotencyDecision.new()
            row = (await conn.execute(SELECT_SQL, ids)).mappings().first()
            if row is None:  # deleted by abandon() between our INSERT and SELECT
                retried = (
                    await conn.execute(
                        INSERT_SQL, {**ids, "hash": request_hash, "locked_until": now + self._lock}
                    )
                ).first()
                if retried is not None:
                    return IdempotencyDecision.new()
                return IdempotencyDecision.in_progress()
            if row["request_hash"] != request_hash:
                return IdempotencyDecision.mismatch()
            if row["state"] == "COMPLETED":
                body = row["response_body"]
                parsed: dict[str, Any] = json.loads(body) if isinstance(body, str) else body or {}
                return IdempotencyDecision.replay(
                    int(row["response_code"]), parsed, row["booking_id"]
                )
            if row["locked_until"] < now:
                await conn.execute(TAKEOVER_SQL, {**ids, "locked_until": now + self._lock})
                return IdempotencyDecision.new()
            return IdempotencyDecision.in_progress()

    async def complete(
        self,
        user_id: str,
        key: str,
        status_code: int,
        body: dict[str, Any],
        booking_id: UUID | None,
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                COMPLETE_SQL,
                {
                    "user_id": user_id,
                    "key": key,
                    "code": status_code,
                    "body": json.dumps(body, separators=(",", ":")),
                    "booking_id": booking_id,
                },
            )

    async def abandon(self, user_id: str, key: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(ABANDON_SQL, {"user_id": user_id, "key": key})
