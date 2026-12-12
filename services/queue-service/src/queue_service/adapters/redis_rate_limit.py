"""Fixed-window rate limiter: rl:{key}:{window} counters (plan §5.3)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any


class RedisRateLimiter:
    def __init__(self, redis: Any, now: Callable[[], float] = time.time) -> None:
        self._redis = redis
        self._now = now

    async def hit(self, key: str, limit: int, window_s: int) -> bool:
        window = int(self._now() // window_s)
        redis_key = f"rl:{key}:{window}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_s * 2)
            count, _ = await pipe.execute()
        return int(count) <= limit
