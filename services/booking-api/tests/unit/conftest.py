from __future__ import annotations

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from booking_api.domain.models import Train
from fakes import (
    FakeBotScorer,
    FakePaymentClient,
    InMemoryBookingStore,
    InMemoryIdempotencyStore,
    StaticAdmissionVerifier,
)
from tatkal_common.clock import FixedClock

NOW = datetime(2026, 12, 10, 4, 30, 5, tzinfo=UTC)


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(NOW)


def make_train(train_id: str = "T-1", seats: int = 3, opens_in_s: float = -5) -> Train:
    return Train(
        id=train_id,
        name="Rajdhani Express",
        journey_date=date(2026, 12, 11),
        tatkal_opens_at=NOW + timedelta(seconds=opens_in_s),
        fare_paise=150_000,
        total_seats=seats,
    )


@pytest.fixture
def store(clock: FixedClock) -> InMemoryBookingStore:
    s = InMemoryBookingStore(clock)
    s.add_train(make_train())
    return s


@pytest.fixture
def idem() -> InMemoryIdempotencyStore:
    return InMemoryIdempotencyStore()


@pytest.fixture
def payments() -> FakePaymentClient:
    return FakePaymentClient()


@pytest.fixture
def bots() -> FakeBotScorer:
    return FakeBotScorer()


@pytest.fixture
def admission() -> StaticAdmissionVerifier:
    return StaticAdmissionVerifier()
