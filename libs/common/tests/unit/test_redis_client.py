from __future__ import annotations

import pytest
import redis.asyncio as aioredis
from tatkal_common.redis_client import make_redis

pytestmark = pytest.mark.unit


async def test_make_redis_uses_blocking_pool() -> None:
    client = make_redis("redis://localhost:1/0", max_connections=7, timeout_s=0.5)
    pool = client.connection_pool
    assert isinstance(pool, aioredis.BlockingConnectionPool)
    assert pool.max_connections == 7
    assert pool.timeout == 0.5
    await client.aclose()
