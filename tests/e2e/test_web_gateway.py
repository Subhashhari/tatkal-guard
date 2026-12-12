"""nginx gateway: static UI, version.json, /api proxying and request-id propagation."""

from __future__ import annotations

import httpx
import pytest
from conftest import GIT_SHA, WEB_URL

pytestmark = pytest.mark.e2e


async def test_gateway() -> None:
    async with httpx.AsyncClient(base_url=WEB_URL, timeout=15) as web:
        index = await web.get("/")
        assert index.status_code == 200
        assert "TatkalGuard" in index.text
        assert (await web.get("/app.js")).status_code == 200

        version = await web.get("/version.json")
        assert version.status_code == 200
        assert "no-store" in version.headers["cache-control"]
        if GIT_SHA:
            assert version.json()["git_sha"] == GIT_SHA

        trains = await web.get("/api/booking/v1/trains", headers={"X-Request-Id": "e2e-req-123"})
        assert trains.status_code == 200
        assert isinstance(trains.json(), list)
        assert trains.headers["x-request-id"] == "e2e-req-123"

        missing = await web.get("/api/queue/v1/queue/NO-SUCH-TRAIN/stats")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "TRAIN_NOT_FOUND"
        assert missing.headers["x-request-id"]

        assert (await web.get("/api/booking/version")).json()["service"] == "booking-api"
        assert (await web.get("/api/queue/version")).json()["service"] == "queue-service"
        assert (await web.get("/healthz")).text.strip() == "ok"
