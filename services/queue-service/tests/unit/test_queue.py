"""queue-service unit tests on fakeredis (plan §6.2 queue cases)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import fakeredis
import httpx
import jwt
import pytest
import respx
import structlog
from helpers import KEY, OPENS, StaticTrainCatalog, client, make_container
from queue_service.adapters.train_catalog_http import HttpTrainCatalog
from queue_service.domain.admitter import Admitter
from tatkal_common.clock import FixedClock
from tatkal_common.leader import RedisLeaderLock, run_as_leader
from tatkal_contracts.queue import ADMISSION_ISSUER

pytestmark = pytest.mark.unit


def H(user: str, ip: str = "10.0.0.1") -> dict[str, str]:
    return {"X-User-Id": user, "X-Forwarded-For": ip}


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(OPENS - timedelta(minutes=5))


async def test_fifo_order_and_idempotent_join(clock: FixedClock) -> None:
    container = make_container(clock)
    async with client(container) as c:
        positions = []
        for i in range(5):
            clock.advance(0.001)
            r = await c.post("/v1/queue/T-1/join", headers=H(f"user_{i}", f"10.0.0.{i}"))
            assert r.status_code == 202
            positions.append(r.json()["position"])
        assert positions == [0, 1, 2, 3, 4]
        again = await c.post("/v1/queue/T-1/join", headers=H("user_2", "10.0.1.1"))
        assert again.json()["position"] == 2
        assert again.json()["queue_length"] == 5
        status = await c.get("/v1/queue/T-1/status", headers=H("user_4"))
        assert status.status_code == 202
        assert status.json()["state"] == "WAITING"
        # 300 s until opening + 4 / 10 per second
        assert status.json()["eta_s"] == 301
        stranger = await c.get("/v1/queue/T-1/status", headers=H("user_x"))
        assert stranger.json() == {"state": "NOT_IN_QUEUE"}


async def test_no_admission_before_opens_at(clock: FixedClock) -> None:
    container = make_container(clock)
    async with client(container) as c:
        await c.post("/v1/queue/T-1/join", headers=H("user_a"))
    assert await container.admitter.tick() == 0
    clock.advance(1)
    assert await container.admitter.tick() == 0


async def test_admitter_rate_with_carry(clock: FixedClock) -> None:
    container = make_container(clock, ADMIT_RATE_PER_SEC=2.5)
    async with client(container) as c:
        for i in range(30):
            await c.post("/v1/queue/T-1/join", headers=H(f"user_{i:02d}", f"10.1.0.{i}"))
    clock.set(OPENS)
    assert await container.admitter.tick() == 0  # first tick only records the start time
    admitted = []
    for _ in range(10):  # 10 ticks x 0.2 s = 2 s -> floor(2.5 * 2) = 5 users
        clock.advance(0.2)
        admitted.append(await container.admitter.tick())
    assert sum(admitted) == 5
    assert admitted[:2] == [0, 1]  # 0.5 carried, then 1.0 -> one user
    assert await container.store.admitted_total("T-1") == 5
    # a long leadership gap is capped at one second of budget
    clock.advance(30)
    assert await container.admitter.tick() == 2


async def test_empty_queue_does_not_bank_budget(clock: FixedClock) -> None:
    container = make_container(clock, ADMIT_RATE_PER_SEC=10)
    clock.set(OPENS)
    await container.admitter.tick()
    for _ in range(5):
        clock.advance(1)
        assert await container.admitter.tick() == 0
    async with client(container) as c:
        for i in range(20):
            await c.post("/v1/queue/T-1/join", headers=H(f"user_{i:02d}", f"10.2.0.{i}"))
    clock.advance(0.5)
    assert await container.admitter.tick() == 5


async def test_admitted_user_gets_valid_token(clock: FixedClock) -> None:
    container = make_container(clock, ADMIT_RATE_PER_SEC=100)
    async with client(container) as c:
        await c.post("/v1/queue/T-1/join", headers=H("user_tok"))
        clock.set(OPENS)
        await container.admitter.tick()
        clock.advance(0.1)
        with structlog.testing.capture_logs() as logs:
            await container.admitter.tick()
        assert any(e["event"] == "queue_admitted" for e in logs)
        status = await c.get("/v1/queue/T-1/status", headers=H("user_tok"))
        assert status.status_code == 200
        body = status.json()
        assert body["state"] == "ADMITTED"
        claims = jwt.decode(
            body["admission_token"],
            KEY,
            algorithms=["HS256"],
            options={"verify_exp": False, "verify_iat": False},
        )
        assert claims["iss"] == ADMISSION_ISSUER
        assert (claims["sub"], claims["train_id"]) == ("user_tok", "T-1")
        assert claims["exp"] - claims["iat"] == 300
        # join after admission returns the same token, not a new queue slot
        rejoin = await c.post("/v1/queue/T-1/join", headers=H("user_tok"))
        assert rejoin.status_code == 200
        assert rejoin.json()["admission_token"] == body["admission_token"]
        stats = await c.get("/v1/queue/T-1/stats")
        assert stats.json()["admitted_total"] == 1
        assert stats.json()["queue_length"] == 0


async def test_token_verifies_in_booking_api(clock: FixedClock) -> None:
    """Cross-package contract: queue-service issues, booking-api verifies with the same key."""
    from booking_api.adapters.admission_jwt import JwtAdmissionVerifier

    container = make_container(clock, ADMIT_RATE_PER_SEC=100)
    await container.store.join("T-1", "user_xc")
    (admission,) = await container.store.admit("T-1", 1, 300, OPENS)
    token = container.issuer.issue(admission)
    claims = JwtAdmissionVerifier(KEY).verify(token, "T-1", "user_xc", OPENS + timedelta(seconds=5))
    assert claims.jti == admission.jti


async def test_queue_not_open_and_unknown_train(clock: FixedClock) -> None:
    catalog = StaticTrainCatalog({"T-1": OPENS, "T-LATER": OPENS + timedelta(hours=2)})
    async with client(make_container(clock, catalog=catalog)) as c:
        early = await c.post("/v1/queue/T-LATER/join", headers=H("user_e"))
        assert early.status_code == 425
        assert early.json()["error"]["code"] == "QUEUE_NOT_OPEN"
        assert early.headers["retry-after"] == "1"
        missing = await c.post("/v1/queue/NOPE/join", headers=H("user_e"))
        assert missing.status_code == 404
        assert (await c.get("/v1/queue/NOPE/stats")).status_code == 404
        bad_user = await c.post("/v1/queue/T-1/join", headers=H("x"))
        assert bad_user.status_code == 400


async def test_join_rate_limit_per_ip(clock: FixedClock) -> None:
    async with client(make_container(clock, JOIN_RATE_LIMIT_PER_IP=3)) as c:
        with structlog.testing.capture_logs() as logs:
            codes = [
                (await c.post("/v1/queue/T-1/join", headers=H(f"user_{i}", "9.9.9.9"))).status_code
                for i in range(5)
            ]
        assert codes == [202, 202, 202, 429, 429]
        assert any(e["event"] == "queue_rate_limited" for e in logs)
        other_ip = await c.post("/v1/queue/T-1/join", headers=H("user_z", "8.8.8.8"))
        assert other_ip.status_code == 202
        clock.advance(10)  # next window
        later = await c.post("/v1/queue/T-1/join", headers=H("user_9", "9.9.9.9"))
        assert later.status_code == 202


async def test_sim_client_ip_only_when_trusted(clock: FixedClock) -> None:
    trusted = make_container(clock, JOIN_RATE_LIMIT_PER_IP=1, TRUST_SIM_CLIENT_IP=True)
    async with client(trusted) as c:
        a = await c.post(
            "/v1/queue/T-1/join", headers={**H("user_1"), "X-Sim-Client-Ip": "1.1.1.1"}
        )
        b = await c.post(
            "/v1/queue/T-1/join", headers={**H("user_2"), "X-Sim-Client-Ip": "2.2.2.2"}
        )
    assert (a.status_code, b.status_code) == (202, 202)
    plain = make_container(clock, JOIN_RATE_LIMIT_PER_IP=1)
    async with client(plain) as c:
        a = await c.post(
            "/v1/queue/T-1/join", headers={**H("user_1"), "X-Sim-Client-Ip": "1.1.1.1"}
        )
        b = await c.post(
            "/v1/queue/T-1/join", headers={**H("user_2"), "X-Sim-Client-Ip": "2.2.2.2"}
        )
    assert (a.status_code, b.status_code) == (202, 429)


async def test_only_leader_admits(clock: FixedClock) -> None:
    redis = fakeredis.FakeAsyncRedis()
    a = make_container(clock, redis=redis, ADMIT_RATE_PER_SEC=50)
    b = make_container(clock, redis=redis, ADMIT_RATE_PER_SEC=50)
    for i in range(100):
        await a.store.join("T-1", f"user_{i:03d}")
    clock.set(OPENS)
    lock_a, lock_b = RedisLeaderLock(redis, "a"), RedisLeaderLock(redis, "b")
    ticks = {"a": 0, "b": 0}

    def counting(name: str, admitter: Admitter):  # type: ignore[no-untyped-def]
        async def tick() -> None:
            ticks[name] += 1
            clock.advance(0.2)
            await admitter.tick()

        return tick

    async def no_sleep(_: float) -> None:
        await asyncio.sleep(0)  # yield so both loops interleave

    assert await lock_a.acquire("admitter", 60_000)

    await asyncio.gather(
        run_as_leader(lock_a, "admitter", counting("a", a.admitter), 0.2, sleep=no_sleep,
                      max_iterations=6),
        run_as_leader(lock_b, "admitter", counting("b", b.admitter), 0.2, sleep=no_sleep,
                      max_iterations=6),
    )  # fmt: skip
    assert ticks == {"a": 6, "b": 0}
    assert await a.store.admitted_total("T-1") == 50  # 5 ticks x 0.2 s x 50/s


async def test_queue_reporter_and_background(clock: FixedClock) -> None:
    container = make_container(clock)
    await container.store.join("T-1", "user_r")
    with structlog.testing.capture_logs() as logs:
        assert await container.reporter.tick() == 1
    snap = next(e for e in logs if e["event"] == "queue_snapshot")
    assert (snap["queue_length"], snap["admitted_total"]) == (1, 0)
    assert make_container(clock, RUN_BACKGROUND=True).background()
    async with client(make_container(clock, RUN_BACKGROUND=True)) as c:
        assert (await c.get("/health/ready")).status_code == 200


@respx.mock
async def test_http_train_catalog_caches_and_refreshes_on_miss() -> None:
    route = respx.get("http://booking-api:8000/v1/trains").mock(
        side_effect=[
            httpx.Response(200, json=[{"id": "T-1", "tatkal_opens_at": OPENS.isoformat()}]),
            httpx.Response(
                200,
                json=[
                    {"id": "T-1", "tatkal_opens_at": OPENS.isoformat()},
                    {"id": "T-NEW", "tatkal_opens_at": OPENS.isoformat()},
                ],
            ),
        ]
    )
    now = {"t": 100.0}
    async with httpx.AsyncClient() as http:
        catalog = HttpTrainCatalog(
            http, "http://booking-api:8000", timedelta(minutes=15), monotonic=lambda: now["t"]
        )
        assert (await catalog.get("T-1")) is not None
        assert (await catalog.get("T-1")) is not None
        assert route.call_count == 1
        assert await catalog.get("T-NEW") is None  # cache is fresh (< 2 s): no refetch
        now["t"] += 3
        assert (await catalog.get("T-NEW")) is not None
        assert route.call_count == 2
        active = await catalog.open_or_opening(OPENS + timedelta(minutes=1))
        assert {t.id for t in active} == {"T-1", "T-NEW"}
        assert await catalog.open_or_opening(datetime(2027, 1, 1, tzinfo=UTC)) == []


def test_lazy_app(monkeypatch: pytest.MonkeyPatch) -> None:
    import queue_service.main as main

    monkeypatch.setenv("ADMISSION_SIGNING_KEY", KEY)
    assert main.app.title == "queue-service"
    with pytest.raises(AttributeError):
        _ = main.nope  # type: ignore[attr-defined]
