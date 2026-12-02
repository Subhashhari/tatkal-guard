from __future__ import annotations

import asyncio
import uuid

import fakeredis
import pytest
from fakes import InMemoryPaymentStore, RecordingSleep, make_processor
from payment_mock.adapters.redis_store import RedisPaymentStore
from payment_mock.domain.processor import (
    IdempotencyKeyReused,
    PaymentRecord,
    charge_hash,
)
from payment_mock.settings import PaymentSettings
from tatkal_contracts.payment import ChargeRequest, PaymentStatus

pytestmark = pytest.mark.unit


def req(amount: int = 1000, booking: uuid.UUID | None = None) -> ChargeRequest:
    return ChargeRequest(booking_id=booking or uuid.uuid4(), user_id="user_1", amount_paise=amount)


async def test_failure_rate_statistics_with_seeded_rng() -> None:
    proc = make_processor(seed=42, failure_rate=0.3, latency_ms=0)
    results = [await proc.process(req(), f"key-{i:06d}") for i in range(2000)]
    failed = sum(1 for r in results if r.record.status is PaymentStatus.FAILED) / 2000
    assert 0.27 <= failed <= 0.33
    again = make_processor(seed=42, failure_rate=0.3, latency_ms=0)
    statuses = [(await again.process(req(), f"key-{i:06d}")).record.status for i in range(50)]
    assert statuses == [r.record.status for r in results[:50]]


async def test_latency_jitter_within_20_percent() -> None:
    sleep = RecordingSleep()
    proc = make_processor(seed=1, latency_ms=100, sleep=sleep)
    for i in range(300):
        await proc.process(req(), f"lat-key-{i:04d}")
    assert len(sleep.calls) == 300
    assert all(0.08 <= s <= 0.12 for s in sleep.calls)
    assert max(sleep.calls) - min(sleep.calls) > 0.02


async def test_zero_latency_never_sleeps() -> None:
    sleep = RecordingSleep()
    await make_processor(latency_ms=0, sleep=sleep).process(req(), "nolatency")
    assert sleep.calls == []


async def test_replay_returns_same_record() -> None:
    proc = make_processor()
    r = req()
    first = await proc.process(r, "booking:abc")
    second = await proc.process(r, "booking:abc")
    assert not first.replay
    assert second.replay
    assert second.record == first.record
    assert await proc.lookup("booking:abc") == first.record
    assert await proc.lookup("unknown-key") is None


async def test_same_key_different_body_is_rejected() -> None:
    proc = make_processor()
    booking = uuid.uuid4()
    await proc.process(req(1000, booking), "booking:xyz")
    with pytest.raises(IdempotencyKeyReused):
        await proc.process(req(2000, booking), "booking:xyz")


@pytest.mark.parametrize(
    ("allow", "header", "expected"),
    [
        (True, "fail", PaymentStatus.FAILED),
        (True, "succeed", PaymentStatus.SUCCEEDED),
        (False, "fail", PaymentStatus.SUCCEEDED),
        (True, "bogus", PaymentStatus.SUCCEEDED),
    ],
)
async def test_forced_outcome_flag(allow: bool, header: str, expected: PaymentStatus) -> None:
    proc = make_processor(allow_forced=allow, failure_rate=0.0)
    assert (await proc.process(req(), "forced-key", header)).record.status is expected


async def test_forced_succeed_overrides_failure_rate() -> None:
    proc = make_processor(allow_forced=True, failure_rate=1.0)
    assert (await proc.process(req(), "k-forced-1", "succeed")).record.status is (
        PaymentStatus.SUCCEEDED
    )
    assert (await proc.process(req(), "k-forced-2")).record.status is PaymentStatus.FAILED


async def test_concurrent_first_calls_share_one_record() -> None:
    store = InMemoryPaymentStore()
    proc = make_processor(store)
    r = req()
    results = await asyncio.gather(*(proc.process(r, "race-key-1") for _ in range(20)))
    assert len({x.record.payment_id for x in results}) == 1
    assert sum(1 for x in results if not x.replay) == 1


async def test_concurrent_race_with_different_body_loses() -> None:
    store = InMemoryPaymentStore()
    proc = make_processor(store)
    booking = uuid.uuid4()
    outcomes = await asyncio.gather(
        proc.process(req(1, booking), "race-key-2"),
        proc.process(req(2, booking), "race-key-2"),
        return_exceptions=True,
    )
    assert sum(1 for o in outcomes if isinstance(o, IdempotencyKeyReused)) == 1


def test_record_json_roundtrip_and_hash() -> None:
    record = PaymentRecord("p1", PaymentStatus.FAILED, "h", "b", "u", 5, "2026-12-10T00:00:00")
    assert PaymentRecord.from_json(record.to_json()) == record
    r = req()
    assert charge_hash(r) == charge_hash(ChargeRequest.model_validate(r.model_dump()))


async def test_redis_store_set_nx_semantics() -> None:
    redis = fakeredis.FakeAsyncRedis()
    store = RedisPaymentStore(redis)
    a = PaymentRecord("p_a", PaymentStatus.SUCCEEDED, "h", "b", "u", 5, "t")
    b = PaymentRecord("p_b", PaymentStatus.SUCCEEDED, "h", "b", "u", 5, "t")
    assert await store.put_if_absent("k1", a, 60) == a
    assert await store.put_if_absent("k1", b, 60) == a
    assert await store.get("k1") == a
    assert await store.get("missing") is None
    assert 0 < await redis.ttl("pay:k1") <= 60


def test_settings_seed_parsing() -> None:
    assert PaymentSettings(PAYMENT_SEED="").seed() is None
    assert PaymentSettings(PAYMENT_SEED=" 12 ").seed() == 12
