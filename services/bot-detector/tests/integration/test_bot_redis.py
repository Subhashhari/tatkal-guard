"""bot-detector against real Redis: sliding windows and the /v1/score latency budget."""

from __future__ import annotations

import os
import shutil
import statistics
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import redis.asyncio as aioredis
from bot_detector.container import assemble
from bot_detector.main import create_app
from bot_detector.rate_counter import RedisRateCounter
from bot_detector.settings import BotSettings
from tatkal_common.clock import SystemClock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))
from helpers import train_small_model

pytestmark = pytest.mark.integration

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:56379/0")


async def test_rate_counter_windows_on_real_redis() -> None:
    redis = aioredis.from_url(REDIS_URL)
    counter = RedisRateCounter(redis)
    ip = f"10.9.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"
    t0 = datetime.now(UTC)
    for i in range(12):
        await counter.record_and_get(ip, f"user_{i % 3}", t0 + timedelta(seconds=i * 5))
    stats = await counter.record_and_get(ip, "user_0", t0 + timedelta(seconds=60))
    # window (0, 60]: requests at 5..55 s (11) + this one; the t0 entry dropped out
    assert stats.ip_req_60s == 12
    assert stats.ip_req_10s == 2 + 1  # 55 s, 50 s (score >= 50) and now
    assert stats.ip_distinct_users_60s == 3
    assert 0 < await redis.ttl(f"bd:ip:{ip}") <= 70
    await redis.aclose()


async def test_score_latency_budget(tmp_path: Path) -> None:
    model_dir = train_small_model(tmp_path / "model")
    redis = aioredis.from_url(REDIS_URL)

    async def ready() -> bool:
        return True

    container = assemble(
        BotSettings(MODEL_DIR=str(model_dir), RUN_BACKGROUND=False),
        RedisRateCounter(redis),
        SystemClock(),
        ready,
    )
    app = create_app(container)
    body = {
        "request_id": "r",
        "user_id": "user_lat",
        "client_ip": "10.200.0.1",
        "train_id": "T",
        "telemetry": {"form_fill_ms": 20000, "mouse_moves": 100},
    }
    durations = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://b") as c:
        for _ in range(1000):
            start = time.perf_counter()
            r = await c.post("/v1/score", json=body)
            durations.append((time.perf_counter() - start) * 1000)
            assert r.status_code == 200
    p95 = statistics.quantiles(durations, n=100)[94]
    print(f"/v1/score p50={statistics.median(durations):.2f}ms p95={p95:.2f}ms")
    assert p95 < 20
    await redis.aclose()
    shutil.rmtree(model_dir, ignore_errors=True)
