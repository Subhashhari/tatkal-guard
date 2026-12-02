from __future__ import annotations

import asyncio

import fakeredis
import pytest
import structlog
from tatkal_common.leader import RedisLeaderLock, run_as_leader

pytestmark = pytest.mark.unit


@pytest.fixture
def redis() -> fakeredis.FakeAsyncRedis:
    return fakeredis.FakeAsyncRedis()


async def test_lock_is_exclusive_and_renewable(redis: fakeredis.FakeAsyncRedis) -> None:
    a = RedisLeaderLock(redis, owner_id="a")
    b = RedisLeaderLock(redis, owner_id="b")
    assert await a.acquire("admitter", 5000)
    assert not await b.acquire("admitter", 5000)
    assert await a.acquire("admitter", 5000)  # renew
    assert await redis.get("lock:admitter") == b"a"


async def test_lock_expires(redis: fakeredis.FakeAsyncRedis) -> None:
    a = RedisLeaderLock(redis, owner_id="a")
    b = RedisLeaderLock(redis, owner_id="b")
    assert await a.acquire("sweeper", 100)
    await asyncio.sleep(0.2)
    assert await b.acquire("sweeper", 100)


async def test_release_only_by_owner(redis: fakeredis.FakeAsyncRedis) -> None:
    a = RedisLeaderLock(redis, owner_id="a")
    b = RedisLeaderLock(redis, owner_id="b")
    assert await a.acquire("x", 5000)
    await b.release("x")
    assert await redis.get("lock:x") == b"a"
    await a.release("x")
    assert await redis.get("lock:x") is None
    assert RedisLeaderLock(redis).owner_id  # random owner id by default


async def _no_sleep(_: float) -> None:
    await asyncio.sleep(0)


async def test_only_leader_ticks(redis: fakeredis.FakeAsyncRedis) -> None:
    ticks = {"a": 0, "b": 0}

    def make_tick(name: str):  # type: ignore[no-untyped-def]
        async def tick() -> None:
            ticks[name] += 1

        return tick

    a = RedisLeaderLock(redis, owner_id="a")
    b = RedisLeaderLock(redis, owner_id="b")
    assert await a.acquire("admit", 60_000)
    await asyncio.gather(
        run_as_leader(a, "admit", make_tick("a"), 0.2, sleep=_no_sleep, max_iterations=5),
        run_as_leader(b, "admit", make_tick("b"), 0.2, sleep=_no_sleep, max_iterations=5),
    )
    assert ticks == {"a": 5, "b": 0}
    assert await redis.get("lock:admit") is None  # released on exit


async def test_tick_errors_are_logged_and_loop_continues(redis: fakeredis.FakeAsyncRedis) -> None:
    calls = 0

    async def tick() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("boom")

    with structlog.testing.capture_logs() as logs:
        await run_as_leader(
            RedisLeaderLock(redis), "t", tick, 0.1, sleep=_no_sleep, max_iterations=3
        )
    assert calls == 3
    assert sum(1 for e in logs if e["event"] == "background_tick_failed") == 3


async def test_cancellation_propagates(redis: fakeredis.FakeAsyncRedis) -> None:
    lock = RedisLeaderLock(redis, owner_id="c")

    async def tick() -> None:
        await asyncio.sleep(10)

    task = asyncio.create_task(run_as_leader(lock, "c", tick, 0.1))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await redis.get("lock:c") is None
