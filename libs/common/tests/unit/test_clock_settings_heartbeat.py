from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import structlog
from tatkal_common.clock import FixedClock, SystemClock
from tatkal_common.heartbeat import Heartbeat, run_heartbeat
from tatkal_common.settings import BaseServiceSettings

pytestmark = pytest.mark.unit


def test_system_clock_is_aware_utc() -> None:
    now = SystemClock().now()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


def test_fixed_clock_advance_and_set() -> None:
    start = datetime(2026, 12, 10, 4, 25, tzinfo=UTC)
    clock = FixedClock(start)
    assert clock.now() == start
    clock.advance(90)
    assert clock.now() == start + timedelta(seconds=90)
    later = datetime(2026, 12, 11, tzinfo=UTC)
    clock.set(later)
    assert clock.now() == later
    assert FixedClock().now().tzinfo is not None


def test_fixed_clock_rejects_naive() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FixedClock(datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="timezone-aware"):
        FixedClock().set(datetime(2026, 1, 1))


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERVICE_NAME", "queue-service")
    monkeypatch.setenv("VERSION", "deadbee")
    monkeypatch.setenv("RUN_BACKGROUND", "false")
    monkeypatch.setenv("UVICORN_WORKERS", "4")
    s = BaseServiceSettings()
    assert s.SERVICE_NAME == "queue-service"
    assert s.RUN_BACKGROUND is False
    assert s.UVICORN_WORKERS == 4
    assert s.LOG_FILE == ""
    assert s.version_info() == {
        "service": "queue-service",
        "version": "deadbee",
        "git_sha": "deadbee",
    }


async def test_heartbeat_tick_logs_event() -> None:
    with structlog.testing.capture_logs() as logs:
        await Heartbeat().tick()
    assert logs[0]["event"] == "heartbeat"


async def test_run_heartbeat_loops_with_injected_sleep() -> None:
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    with structlog.testing.capture_logs() as logs:
        await run_heartbeat(5.0, sleep=fake_sleep, max_iterations=3)
    assert sleeps == [5.0, 5.0, 5.0]
    assert [entry["event"] for entry in logs] == ["heartbeat"] * 3
