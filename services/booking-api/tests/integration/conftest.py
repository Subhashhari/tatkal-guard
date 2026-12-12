"""Integration fixtures: real Postgres from docker-compose.test.yml, migrated once per session."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from booking_api.adapters.pg_engine import create_engine
from booking_api.adapters.pg_store import PgBookingStore
from booking_api.domain.models import CreateTrain, Train
from sqlalchemy.ext.asyncio import AsyncEngine

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+asyncpg://tatkal:tatkal@localhost:55432/tatkal"
)
SERVICE_ROOT = Path(__file__).resolve().parents[2]


def alembic_config() -> Config:
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    return cfg


@pytest.fixture(scope="session", autouse=True)
def _migrated() -> None:
    command.upgrade(alembic_config(), "head")


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    eng = create_engine(DATABASE_URL, pool_size=20, max_overflow=10, pool_timeout=60)
    yield eng
    await eng.dispose()


@pytest.fixture
def store(engine: AsyncEngine) -> PgBookingStore:
    return PgBookingStore(engine)


TrainFactory = Callable[..., Coroutine[Any, Any, Train]]


@pytest.fixture
def new_train(store: PgBookingStore) -> TrainFactory:
    async def make(seats: int = 10, opens_in_s: int = -60) -> Train:
        return await store.create_train(
            CreateTrain(
                id=f"T-{uuid.uuid4().hex[:8]}",
                name="Integration Express",
                journey_date=date(2026, 12, 20),
                tatkal_opens_at=datetime.now(UTC) + timedelta(seconds=opens_in_s),
                fare_paise=120_000,
                total_seats=seats,
            )
        )

    return make
