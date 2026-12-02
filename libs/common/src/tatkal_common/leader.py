"""Leader election for background loops (plan D6).

With HPA there are many replicas, but the admitter, sweeper and snapshot reporters must run
once per cluster. Each loop iteration tries to acquire (or renew) a lease; only the holder ticks.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from tatkal_common.logging import get_logger

_ACQUIRE_LUA = """
local v = redis.call('GET', KEYS[1])
if not v then
  redis.call('SET', KEYS[1], ARGV[1], 'PX', ARGV[2])
  return 1
end
if v == ARGV[1] then
  redis.call('PEXPIRE', KEYS[1], ARGV[2])
  return 1
end
return 0
"""

_RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


class LeaderLock(Protocol):
    async def acquire(self, name: str, ttl_ms: int) -> bool:
        """Acquire or renew the lease ``name``. True if this process holds it."""
        ...

    async def release(self, name: str) -> None: ...


class RedisLeaderLock:
    """Lease stored at ``lock:{name}`` holding this process's owner id (plan §5.3)."""

    def __init__(self, redis: Any, owner_id: str | None = None) -> None:
        self._redis = redis
        self.owner_id = owner_id or uuid.uuid4().hex
        self._acquire = redis.register_script(_ACQUIRE_LUA)
        self._release = redis.register_script(_RELEASE_LUA)

    @staticmethod
    def key(name: str) -> str:
        return f"lock:{name}"

    async def acquire(self, name: str, ttl_ms: int) -> bool:
        result = await self._acquire(keys=[self.key(name)], args=[self.owner_id, ttl_ms])
        return bool(int(result))

    async def release(self, name: str) -> None:
        await self._release(keys=[self.key(name)], args=[self.owner_id])


async def run_as_leader(
    lock: LeaderLock,
    name: str,
    tick: Callable[[], Awaitable[object]],
    interval_s: float,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    max_iterations: int | None = None,
) -> None:
    """Run ``tick`` every ``interval_s`` while holding the ``name`` lease.

    The lease TTL is three intervals (at least 2 s), so a crashed leader is replaced quickly.
    Exceptions from ``tick`` are logged and the loop continues.
    """
    log = get_logger(loop=name)
    ttl_ms = max(int(interval_s * 3000), 2000)
    iterations = 0
    try:
        while max_iterations is None or iterations < max_iterations:
            iterations += 1
            try:
                if await lock.acquire(name, ttl_ms):
                    await tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("background_tick_failed")
            await sleep(interval_s)
    finally:
        try:
            await lock.release(name)
        except Exception:  # pragma: no cover - best effort on shutdown
            log.warning("leader_release_failed")
