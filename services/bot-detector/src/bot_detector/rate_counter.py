"""Sliding-window request-rate signals in Redis (plan §5.3: bd:ip, bd:ipu, bd:user).

One Lua call records the request and returns all four counters atomically.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Protocol

from tatkal_botfeatures import RateStats

WINDOW_MS = 60_000
SHORT_WINDOW_MS = 10_000
KEY_TTL_S = 70

_RECORD_LUA = """
local now = tonumber(ARGV[1])
local long_ago = now - tonumber(ARGV[3])
local short_ago = now - tonumber(ARGV[4])
local ttl = tonumber(ARGV[5])
redis.call('ZADD', KEYS[1], now, ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', long_ago)
redis.call('EXPIRE', KEYS[1], ttl)
redis.call('ZADD', KEYS[2], now, ARGV[6])
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', long_ago)
redis.call('EXPIRE', KEYS[2], ttl)
redis.call('ZADD', KEYS[3], now, ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', long_ago)
redis.call('EXPIRE', KEYS[3], ttl)
return {
  redis.call('ZCOUNT', KEYS[1], short_ago, '+inf'),
  redis.call('ZCARD', KEYS[1]),
  redis.call('ZCARD', KEYS[2]),
  redis.call('ZCARD', KEYS[3])
}
"""


class RateCounter(Protocol):
    async def record_and_get(self, client_ip: str, user_id: str, now: datetime) -> RateStats: ...


class RedisRateCounter:
    def __init__(self, redis: Any) -> None:
        self._script = redis.register_script(_RECORD_LUA)

    async def record_and_get(self, client_ip: str, user_id: str, now: datetime) -> RateStats:
        now_ms = int(now.timestamp() * 1000)
        result = await self._script(
            keys=[f"bd:ip:{client_ip}", f"bd:ipu:{client_ip}", f"bd:user:{user_id}"],
            args=[now_ms, f"{now_ms}-{uuid.uuid4().hex[:8]}", WINDOW_MS, SHORT_WINDOW_MS,
                  KEY_TTL_S, user_id],
        )  # fmt: skip
        ip10, ip60, distinct, user60 = (int(v) for v in result)
        return RateStats(
            ip_req_10s=ip10, ip_req_60s=ip60, ip_distinct_users_60s=distinct, user_req_60s=user60
        )
