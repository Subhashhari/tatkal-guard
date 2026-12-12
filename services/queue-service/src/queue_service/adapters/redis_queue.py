"""Redis QueueStore backed by the Lua scripts in ./lua (plan §5.3)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from queue_service.domain.ports import Admission, AdmitState

LUA_DIR = Path(__file__).parent / "lua"


def _lua(name: str) -> str:
    return (LUA_DIR / name).read_text(encoding="utf-8")


def _text(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


class RedisQueueStore:
    def __init__(self, redis: Any, ttl_s: int = 300) -> None:
        self._redis = redis
        self._ttl = ttl_s
        self._join = redis.register_script(_lua("join.lua"))
        self._admit = redis.register_script(_lua("admit.lua"))

    @staticmethod
    def queue_key(train_id: str) -> str:
        return f"q:{train_id}"

    @staticmethod
    def admission_key(train_id: str, user_id: str) -> str:
        return f"adm:{train_id}:{user_id}"

    async def join(self, train_id: str, user_id: str) -> int:
        position, _ = await self._join(
            keys=[
                self.queue_key(train_id),
                self.admission_key(train_id, user_id),
                f"q_last:{train_id}",
            ],
            args=[user_id],
        )
        return int(position)

    async def position(self, train_id: str, user_id: str) -> int | None:
        rank = await self._redis.zrank(self.queue_key(train_id), user_id)
        return int(rank) if rank is not None else None

    async def length(self, train_id: str) -> int:
        return int(await self._redis.zcard(self.queue_key(train_id)))

    async def admit(self, train_id: str, n: int, ttl_s: int, now: datetime) -> list[Admission]:
        issued_ms = int(now.timestamp() * 1000)
        raw = await self._admit(
            keys=[self.queue_key(train_id), f"adm_total:{train_id}"],
            args=[n, ttl_s, issued_ms, train_id, uuid.uuid4().hex[:16]],
        )
        items = [_text(v) for v in raw]
        issued = datetime.fromtimestamp(issued_ms / 1000, tz=UTC)
        return [
            Admission(train_id, user, jti, issued, issued + timedelta(seconds=ttl_s))
            for user, jti in zip(items[::2], items[1::2], strict=True)
        ]

    async def admission(self, train_id: str, user_id: str) -> Admission | None:
        raw = await self._redis.get(self.admission_key(train_id, user_id))
        if raw is None:
            return None
        jti, issued_ms = _text(raw).split("|", 1)
        issued = datetime.fromtimestamp(int(issued_ms) / 1000, tz=UTC)
        return Admission(train_id, user_id, jti, issued, issued + timedelta(seconds=self._ttl))

    async def admitted_total(self, train_id: str) -> int:
        value = await self._redis.get(f"adm_total:{train_id}")
        return int(value) if value is not None else 0

    async def load_admit_state(self, train_id: str) -> AdmitState:
        data = await self._redis.hgetall(f"admit_carry:{train_id}")
        if not data:
            return AdmitState(last_tick=None, carry=0.0)
        fields = {_text(k): _text(v) for k, v in data.items()}
        last = datetime.fromtimestamp(int(fields["last_ms"]) / 1000, tz=UTC)
        return AdmitState(last_tick=last, carry=float(fields.get("carry", "0")))

    async def save_admit_state(self, train_id: str, state: AdmitState) -> None:
        if state.last_tick is None:  # pragma: no cover - admitter always sets it
            return
        key = f"admit_carry:{train_id}"
        await self._redis.hset(
            key,
            mapping={"last_ms": int(state.last_tick.timestamp() * 1000), "carry": state.carry},
        )
        await self._redis.expire(key, 86_400)
