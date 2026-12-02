"""queue-service app factory (plan §4.2). ``app`` resolves lazily for uvicorn."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from tatkal_common.errors import error_response, install_error_handlers
from tatkal_common.health import HealthCheck, build_health_router
from tatkal_common.logging import configure_logging
from tatkal_common.middleware import AccessLogMiddleware, RequestIdMiddleware

from queue_service.api.queue import router as queue_router
from queue_service.container import Container, build_container
from queue_service.domain.service import QueueError
from queue_service.settings import QueueSettings

READY_CHECKS = ("redis",)


async def _queue_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, QueueError):  # pragma: no cover
        raise exc
    headers = {"Retry-After": "1"} if exc.status in (425, 429) else None
    return error_response(request, exc.code, exc.status, exc.message, exc.retryable, headers)


def _ready_check(app: FastAPI, name: str) -> HealthCheck:
    async def check() -> bool:
        container: Container | None = getattr(app.state, "container", None)
        return container is not None and await container.ready_checks[name]()

    return check


def _build(settings: QueueSettings, lifespan: Any) -> FastAPI:
    app = FastAPI(title="queue-service", version=settings.VERSION, lifespan=lifespan)
    install_error_handlers(app)
    app.add_exception_handler(QueueError, _queue_error)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(queue_router)
    checks = {name: _ready_check(app, name) for name in READY_CHECKS}
    app.include_router(build_health_router(checks, settings.version_info()))
    return app


@asynccontextmanager
async def run_background(container: Container) -> AsyncIterator[None]:
    tasks = [asyncio.create_task(job()) for job in container.background()]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task


def create_app(container: Container) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with run_background(container):
            yield

    app = _build(container.settings, lifespan)
    app.state.container = container
    return app


def create_app_from_env() -> FastAPI:
    settings = QueueSettings()
    configure_logging(
        settings.SERVICE_NAME,
        settings.VERSION,
        settings.POD_NAME,
        settings.LOG_LEVEL,
        settings.LOG_FILE or None,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = await build_container(settings)
        app.state.container = container
        try:
            async with run_background(container):
                yield
        finally:
            await container.aclose()

    return _build(settings, lifespan)


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app_from_env()
    raise AttributeError(name)
