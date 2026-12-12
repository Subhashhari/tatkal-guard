"""Redis client factory.

redis-py's default asyncio pool raises ``MaxConnectionsError`` as soon as more coroutines than
``max_connections`` need a connection at once. A surge must queue instead of failing, so every
service uses a blocking pool that waits up to ``timeout_s`` for a free connection.
"""

from __future__ import annotations

import redis.asyncio as aioredis


def make_redis(url: str, max_connections: int = 200, timeout_s: float = 5.0) -> aioredis.Redis:
    pool = aioredis.BlockingConnectionPool.from_url(
        url, max_connections=max_connections, timeout=timeout_s
    )
    return aioredis.Redis.from_pool(pool)  # the client owns (and closes) the pool
