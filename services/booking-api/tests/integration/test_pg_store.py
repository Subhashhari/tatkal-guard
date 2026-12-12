"""PgBookingStore against real Postgres (plan §6.2 booking-api integration cases)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from booking_api.adapters.pg_leader import PgAdvisoryLeaderLock
from booking_api.adapters.pg_store import PgBookingStore
from booking_api.domain.errors import BookingNotFound, TrainAlreadyExists
from booking_api.domain.models import BookingStatus, CreateTrain, ReserveCommand
from conftest import TrainFactory, alembic_config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration


def reserve_cmd(train_id: str, user: str | None = None, hold_s: int = 300) -> ReserveCommand:
    return ReserveCommand(
        booking_id=uuid.uuid4(),
        train_id=train_id,
        user_id=user or f"u_{uuid.uuid4().hex[:10]}",
        passenger_name="Integration",
        passenger_age=40,
        idempotency_key=uuid.uuid4().hex,
        hold_until=datetime.now(UTC) + timedelta(seconds=hold_s),
    )


async def test_migrations_downgrade_and_upgrade(engine: AsyncEngine) -> None:
    cfg = alembic_config()
    await asyncio.to_thread(command.downgrade, cfg, "base")
    async with engine.connect() as conn:
        tables = (
            await conn.execute(
                text("SELECT count(*) FROM pg_tables WHERE tablename IN ('trains','bookings')")
            )
        ).scalar_one()
    assert tables == 0
    await asyncio.to_thread(command.upgrade, cfg, "head")
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    assert version == "0001_initial"


async def test_create_list_get_train(store: PgBookingStore, new_train: TrainFactory) -> None:
    train = await new_train(seats=5)
    assert await store.get_train(train.id) == train
    assert await store.get_train("missing") is None
    listed = {t.train.id: t.seats_left for t in await store.list_trains()}
    assert listed[train.id] == 5
    counts = await store.count_by_status(train.id)
    assert (counts.available, counts.held, counts.booked) == (5, 0, 0)
    with pytest.raises(TrainAlreadyExists):
        await store.create_train(
            CreateTrain(
                id=train.id,
                name="dup",
                journey_date=train.journey_date,
                tatkal_opens_at=train.tatkal_opens_at,
                fare_paise=1,
                total_seats=1,
            )
        )


async def test_reserve_500_concurrent_on_50_seats(
    store: PgBookingStore, new_train: TrainFactory
) -> None:
    train = await new_train(seats=50)
    holds = await asyncio.gather(*(store.reserve_seat(reserve_cmd(train.id)) for _ in range(500)))
    won = [h for h in holds if h is not None]
    assert len(won) == 50
    assert sorted(h.seat_no for h in won) == list(range(1, 51))
    counts = await store.count_by_status(train.id)
    assert (counts.available, counts.held) == (0, 50)
    assert await store.reserve_seat(reserve_cmd(train.id)) is None
    report = {t.train_id: t for t in await store.invariants()}[train.id]
    assert report.is_ok()


async def test_partial_unique_index_rejects_duplicate_active_booking(
    store: PgBookingStore, engine: AsyncEngine, new_train: TrainFactory
) -> None:
    train = await new_train(seats=2)
    hold = await store.reserve_seat(reserve_cmd(train.id))
    assert hold is not None
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO bookings (id, train_id, seat_no, user_id, passenger_name,"
                    " passenger_age, status, idempotency_key)"
                    " VALUES (:id, :t, :s, 'intruder', 'X', 30, 'CONFIRMED', 'manual-key-1')"
                ),
                {"id": uuid.uuid4(), "t": train.id, "s": hold.seat_no},
            )


async def test_confirm_is_idempotent(store: PgBookingStore, new_train: TrainFactory) -> None:
    train = await new_train(seats=3)
    hold = await store.reserve_seat(reserve_cmd(train.id))
    assert hold is not None
    first = await store.confirm(hold.booking_id, "pay_1")
    second = await store.confirm(hold.booking_id, "pay_1")
    assert first.status is second.status is BookingStatus.CONFIRMED
    assert second.payment_id == "pay_1"
    counts = await store.count_by_status(train.id)
    assert (counts.booked, counts.held) == (1, 0)
    # a failed/expired booking can't be confirmed afterwards
    failed_hold = await store.reserve_seat(reserve_cmd(train.id))
    assert failed_hold is not None
    await store.fail_and_release(failed_hold.booking_id, "payment_failed")
    still_failed = await store.confirm(failed_hold.booking_id, "pay_late")
    assert still_failed.status is BookingStatus.FAILED


async def test_fail_and_release_frees_seat_exactly_once(
    store: PgBookingStore, new_train: TrainFactory
) -> None:
    train = await new_train(seats=1)
    hold = await store.reserve_seat(reserve_cmd(train.id))
    assert hold is not None
    results = await asyncio.gather(
        *(store.fail_and_release(hold.booking_id, "payment_failed") for _ in range(10))
    )
    assert all(r.status is BookingStatus.FAILED for r in results)
    counts = await store.count_by_status(train.id)
    assert (counts.available, counts.held) == (1, 0)
    again = await store.reserve_seat(reserve_cmd(train.id))
    assert again is not None and again.seat_no == 1
    with pytest.raises(BookingNotFound):
        await store.fail_and_release(uuid.uuid4(), "payment_failed")


async def test_expired_holds_and_expiry_status(
    store: PgBookingStore, new_train: TrainFactory
) -> None:
    train = await new_train(seats=3)
    old = await store.reserve_seat(reserve_cmd(train.id, hold_s=-10))
    fresh = await store.reserve_seat(reserve_cmd(train.id, hold_s=300))
    assert old is not None and fresh is not None
    expired = await store.expired_holds(datetime.now(UTC), limit=100)
    ids = {b.id for b in expired}
    assert old.booking_id in ids
    assert fresh.booking_id not in ids
    released = await store.fail_and_release(old.booking_id, "hold_expired")
    assert released.status is BookingStatus.EXPIRED
    assert released.failure_reason == "hold_expired"
    assert (await store.get_booking(old.booking_id)) == released


async def test_invariants_detect_injected_oversell(
    store: PgBookingStore, engine: AsyncEngine, new_train: TrainFactory
) -> None:
    train = await new_train(seats=1)
    hold = await store.reserve_seat(reserve_cmd(train.id))
    assert hold is not None
    await store.confirm(hold.booking_id, "pay_ok")
    intruder = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(text("DROP INDEX bookings_one_active_per_seat"))
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO bookings (id, train_id, seat_no, user_id, passenger_name,"
                    " passenger_age, status, idempotency_key)"
                    " VALUES (:id, :t, 1, 'intruder', 'X', 30, 'CONFIRMED', 'manual-key-2')"
                ),
                {"id": intruder, "t": train.id},
            )
        report = {t.train_id: t for t in await store.invariants()}[train.id]
        assert report.oversold
        assert report.duplicate_seat_assignments == 1
        assert report.confirmed_without_booked_seat == 1
        assert not report.is_ok()
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM bookings WHERE id = :id"), {"id": intruder})
            await conn.execute(
                text(
                    "CREATE UNIQUE INDEX bookings_one_active_per_seat ON bookings"
                    " (train_id, seat_no) WHERE status IN ('PENDING_PAYMENT','CONFIRMED')"
                )
            )


async def test_invariants_detect_orphan_hold(
    store: PgBookingStore, engine: AsyncEngine, new_train: TrainFactory
) -> None:
    train = await new_train(seats=2)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE seats SET status='HELD', booking_id=:b, held_until=now()"
                " WHERE train_id=:t AND seat_no=2"
            ),
            {"b": uuid.uuid4(), "t": train.id},
        )
    report = {t.train_id: t for t in await store.invariants()}[train.id]
    assert report.orphan_holds == 1
    await store.reset_train(train.id)
    report = {t.train_id: t for t in await store.invariants()}[train.id]
    assert report.is_ok()
    assert report.available == 2


async def test_advisory_leader_lock_is_exclusive(engine: AsyncEngine) -> None:
    name = f"sweeper-{uuid.uuid4().hex[:6]}"
    a, b = PgAdvisoryLeaderLock(engine), PgAdvisoryLeaderLock(engine)
    assert await a.acquire(name, 1000)
    assert await a.acquire(name, 1000)  # still held
    assert not await b.acquire(name, 1000)
    await a.release(name)
    await a.release(name)  # no-op
    assert await b.acquire(name, 1000)
    await b.release(name)
