"""bot-detector app factory. ``app`` resolves lazily (no import-time side effects)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from tatkal_common.errors import install_error_handlers
from tatkal_common.health import HealthCheck, build_health_router
from tatkal_common.logging import configure_logging
from tatkal_common.middleware import AccessLogMiddleware, RequestIdMiddleware

from bot_detector.api.score import router as score_router
from bot_detector.container import Container, VersionInfo, build_container
from bot_detector.settings import BotSettings

READY_CHECKS = ("redis", "model")
FAILURE_REASONS = {"model": "model_not_loaded"}


def _ready_check(app: FastAPI, name: str) -> HealthCheck:
    async def check() -> bool:
        container: Container | None = getattr(app.state, "container", None)
        return container is not None and await container.ready_checks[name]()

    return check


class _LazyVersion(VersionInfo):
    def __init__(self, app: FastAPI, settings: BotSettings) -> None:
        self._app = app
        self._fallback = settings

    def _data(self) -> dict[str, str]:
        container: Container | None = getattr(self._app.state, "container", None)
        if container is None:
            return {**self._fallback.version_info(), "model_version": ""}
        return VersionInfo(container.settings, container.holder)._data()


def _build(settings: BotSettings, lifespan: Any) -> FastAPI:
    app = FastAPI(title="bot-detector", version=settings.VERSION, lifespan=lifespan)
    install_error_handlers(app)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(score_router)
    checks = {name: _ready_check(app, name) for name in READY_CHECKS}
    app.include_router(
        build_health_router(checks, _LazyVersion(app, settings), failure_reasons=FAILURE_REASONS)
    )
    return app


@asynccontextmanager
async def _run_background(container: Container) -> AsyncIterator[None]:
    tasks = [asyncio.create_task(job()) for job in container.background()]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task


def create_app(container: Container, start_background: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if start_background:
            async with _run_background(container):
                yield
        else:
            yield

    app = _build(container.settings, lifespan)
    app.state.container = container
    return app


def create_app_from_env() -> FastAPI:
    settings = BotSettings()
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
            async with _run_background(container):
                yield
        finally:
            await container.aclose()

    return _build(settings, lifespan)


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app_from_env()
    raise AttributeError(name)
