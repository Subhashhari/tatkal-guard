"""Error envelope, request-id propagation, access log and health router on a tiny app."""

from __future__ import annotations

import httpx
import pytest
import structlog
from fastapi import FastAPI
from pydantic import BaseModel
from tatkal_common.errors import ApiError, install_error_handlers
from tatkal_common.health import build_health_router
from tatkal_common.middleware import AccessLogMiddleware, RequestIdMiddleware
from tatkal_contracts.errors import ErrorCode

pytestmark = pytest.mark.unit


class Body(BaseModel):
    n: int


def make_app(ready: dict[str, bool]) -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)

    async def check_db() -> bool:
        return ready["db"]

    async def check_slow() -> bool:
        if ready.get("raise"):
            raise RuntimeError("down")
        return True

    app.include_router(
        build_health_router(
            {"db": check_db, "slow": check_slow}, {"service": "svc", "version": "v1"}
        )
    )

    @app.get("/items/{item_id}")
    async def get_item(item_id: str) -> dict[str, str]:
        if item_id == "missing":
            raise ApiError(ErrorCode.TRAIN_NOT_FOUND, 404, "no such train")
        if item_id == "busy":
            raise ApiError(
                ErrorCode.REQUEST_IN_PROGRESS,
                409,
                "busy",
                retryable=True,
                headers={"Retry-After": "1"},
            )
        if item_id == "crash":
            raise RuntimeError("unexpected")
        return {"id": item_id}

    @app.post("/items")
    async def create(body: Body) -> dict[str, int]:
        return {"n": body.n}

    return app


@pytest.fixture
def state() -> dict[str, bool]:
    return {"db": True}


@pytest.fixture
def client(state: dict[str, bool]) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=make_app(state), raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def test_request_id_generated_and_echoed(client: httpx.AsyncClient) -> None:
    r = await client.get("/items/a")
    assert r.status_code == 200
    assert len(r.headers["x-request-id"]) == 32
    r2 = await client.get("/items/a", headers={"X-Request-Id": "abc-123"})
    assert r2.headers["x-request-id"] == "abc-123"
    r3 = await client.get("/items/a", headers={"X-Request-Id": "bad id\twith spaces"})
    assert r3.headers["x-request-id"] != "bad id\twith spaces"


async def test_api_error_envelope(client: httpx.AsyncClient) -> None:
    r = await client.get("/items/missing", headers={"X-Request-Id": "rid-1"})
    assert r.status_code == 404
    assert r.json() == {
        "error": {
            "code": "TRAIN_NOT_FOUND",
            "message": "no such train",
            "retryable": False,
            "request_id": "rid-1",
        }
    }
    busy = await client.get("/items/busy")
    assert busy.status_code == 409
    assert busy.headers["retry-after"] == "1"
    assert busy.json()["error"]["retryable"] is True


async def test_validation_and_unknown_route_and_crash(client: httpx.AsyncClient) -> None:
    bad = await client.post("/items", json={"n": "x"})
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "body.n" in bad.json()["error"]["message"]
    missing = await client.get("/nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    wrong_method = await client.delete("/items/a")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "VALIDATION_ERROR"
    crash = await client.get("/items/crash")
    assert crash.status_code == 500
    assert crash.json()["error"]["code"] == "INTERNAL"
    assert crash.json()["error"]["retryable"] is True


async def test_access_log_uses_route_template(client: httpx.AsyncClient) -> None:
    with structlog.testing.capture_logs() as logs:
        await client.get("/items/xyz", headers={"X-Request-Id": "rid-9"})
        await client.get("/health/live")
        await client.get("/nope")
    access = [e for e in logs if e["event"] == "http_request"]
    assert len(access) == 2  # health probes are not access-logged
    assert access[0]["path"] == "/items/{item_id}"
    assert access[0]["status_code"] == 200
    assert access[0]["method"] == "GET"
    assert access[0]["latency_ms"] >= 0
    assert access[1]["path"] == "<unmatched>"
    assert access[1]["status_code"] == 404


async def test_access_log_on_unhandled_exception(client: httpx.AsyncClient) -> None:
    with structlog.testing.capture_logs() as logs:
        await client.get("/items/crash")
    access = [e for e in logs if e["event"] == "http_request"]
    assert access[0]["status_code"] == 500


async def test_health_endpoints(client: httpx.AsyncClient, state: dict[str, bool]) -> None:
    assert (await client.get("/health/live")).json() == {"status": "ok"}
    ok = await client.get("/health/ready")
    assert ok.status_code == 200
    assert ok.json()["checks"] == {"db": True, "slow": True}
    state["db"] = False
    state["raise"] = True
    down = await client.get("/health/ready")
    assert down.status_code == 503
    assert down.json()["reason"] == "db,slow"
    assert (await client.get("/version")).json() == {"service": "svc", "version": "v1"}


async def test_custom_failure_reason() -> None:
    app = FastAPI()

    async def no_model() -> bool:
        return False

    app.include_router(
        build_health_router({"model": no_model}, {}, failure_reasons={"model": "model_not_loaded"})
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["reason"] == "model_not_loaded"


async def test_non_http_scope_passes_through() -> None:
    seen: list[str] = []

    async def inner(scope, receive, send):  # type: ignore[no-untyped-def]
        seen.append(scope["type"])

    async def noop():  # type: ignore[no-untyped-def]
        return {}

    for mw in (RequestIdMiddleware(inner), AccessLogMiddleware(inner)):
        await mw({"type": "lifespan"}, noop, noop)
    assert seen == ["lifespan", "lifespan"]
