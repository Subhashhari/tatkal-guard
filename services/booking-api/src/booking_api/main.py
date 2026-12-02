"""booking-api app factory (plan §4.2). ``app`` resolves lazily for uvicorn."""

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

from booking_api.api.admin import router as admin_router
from booking_api.api.bookings import router as bookings_router
from booking_api.api.trains import router as trains_router
from booking_api.container import Container, build_container
from booking_api.domain.errors import DomainError
from booking_api.settings import BookingSettings

READY_CHECKS = ("database",)


async def _domain_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):  # pragma: no cover - registered for DomainError only
        raise exc
    return error_response(request, exc.code, exc.status, exc.message, exc.retryable, exc.headers)


def _ready_check(app: FastAPI, name: str) -> HealthCheck:
    async def check() -> bool:
        container: Container | None = getattr(app.state, "container", None)
        return container is not None and await container.ready_checks[name]()

    return check


def _build(settings: BookingSettings, lifespan: Any) -> FastAPI:
    app = FastAPI(title="booking-api", version=settings.VERSION, lifespan=lifespan)
    install_error_handlers(app)
    app.add_exception_handler(DomainError, _domain_error)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(trains_router)
    app.include_router(bookings_router)
    app.include_router(admin_router)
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
    """App wired to a pre-built container; background loops run only if RUN_BACKGROUND."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with run_background(container):
            yield

    app = _build(container.settings, lifespan)
    app.state.container = container
    return app


def create_app_from_env() -> FastAPI:
    settings = BookingSettings()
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
