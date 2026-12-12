"""PgIdempotencyStore against real Postgres."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from booking_api.adapters.pg_idempotency import PgIdempotencyStore
from booking_api.domain.idempotency import DecisionKind
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration


def key() -> str:
    return f"idem-{uuid.uuid4().hex}"


async def test_begin_race_has_exactly_one_new(engine: AsyncEngine) -> None:
    store = PgIdempotencyStore(engine)
    k, now = key(), datetime.now(UTC)
    decisions = await asyncio.gather(*(store.begin("user_r", k, "h1", now) for _ in range(50)))
    kinds = [d.kind for d in decisions]
    assert kinds.count(DecisionKind.NEW) == 1
    assert kinds.count(DecisionKind.IN_PROGRESS) == 49


async def test_complete_then_replay_and_mismatch(engine: AsyncEngine) -> None:
    store = PgIdempotencyStore(engine)
    k, now, bid = key(), datetime.now(UTC), uuid.uuid4()
    assert (await store.begin("user_c", k, "h1", now)).kind is DecisionKind.NEW
    body = {"booking_id": str(bid), "seat_no": 4, "status": "CONFIRMED"}
    await store.complete("user_c", k, 201, body, bid)
    replay = await store.begin("user_c", k, "h1", now)
    assert replay.kind is DecisionKind.REPLAY
    assert (replay.status_code, replay.body, replay.booking_id) == (201, body, bid)
    assert (await store.begin("user_c", k, "other", now)).kind is DecisionKind.MISMATCH
    # same key, different user -> independent
    assert (await store.begin("user_d", k, "h1", now)).kind is DecisionKind.NEW


async def test_stale_in_progress_is_taken_over(engine: AsyncEngine) -> None:
    store = PgIdempotencyStore(engine, lock_s=30)
    k, now = key(), datetime.now(UTC)
    assert (await store.begin("user_s", k, "h", now)).kind is DecisionKind.NEW
    assert (await store.begin("user_s", k, "h", now)).kind is DecisionKind.IN_PROGRESS
    later = now + timedelta(seconds=31)
    assert (await store.begin("user_s", k, "h", later)).kind is DecisionKind.NEW


async def test_abandon_allows_retry(engine: AsyncEngine) -> None:
    store = PgIdempotencyStore(engine)
    k, now = key(), datetime.now(UTC)
    await store.begin("user_a", k, "h", now)
    await store.abandon("user_a", k)
    assert (await store.begin("user_a", k, "h", now)).kind is DecisionKind.NEW
    # abandon never deletes completed rows
    await store.complete("user_a", k, 409, {"error": {"code": "SOLD_OUT"}}, None)
    await store.abandon("user_a", k)
    assert (await store.begin("user_a", k, "h", now)).kind is DecisionKind.REPLAY
