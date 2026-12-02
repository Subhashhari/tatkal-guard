"""payment-mock app factory (plan §4.2).

``uvicorn payment_mock.main:app`` resolves ``app`` lazily through module ``__getattr__``, so
importing this module in tests has no side effects (no logging setup, no Redis connection).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from tatkal_common.errors import install_error_handlers
from tatkal_common.health import HealthCheck, build_health_router
from tatkal_common.logging import configure_logging
from tatkal_common.middleware import AccessLogMiddleware, RequestIdMiddleware

from payment_mock.api.payments import router as payments_router
from payment_mock.container import Container, build_container
from payment_mock.settings import PaymentSettings

READY_CHECKS = ("redis",)


def _ready_check(app: FastAPI, name: str) -> HealthCheck:
    async def check() -> bool:
        container: Container | None = getattr(app.state, "container", None)
        return container is not None and await container.ready_checks[name]()

    return check


def _build(
    settings: PaymentSettings,
    lifespan: Any,
) -> FastAPI:
    app = FastAPI(title="payment-mock", version=settings.VERSION, lifespan=lifespan)
    install_error_handlers(app)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(payments_router)
    checks = {name: _ready_check(app, name) for name in READY_CHECKS}
    app.include_router(build_health_router(checks, settings.version_info()))
    return app


def create_app(container: Container) -> FastAPI:
    """App wired to an already-built container (unit tests pass in-memory fakes)."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield

    app = _build(container.settings, lifespan)
    app.state.container = container
    return app


def _env_lifespan(
    settings: PaymentSettings,
) -> Any:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = await build_container(settings)
        app.state.container = container
        try:
            yield
        finally:
            await container.aclose()

    lifespan_fn: Any = lifespan
    return lifespan_fn


def create_app_from_env() -> FastAPI:
    """Production app: settings from env, container built in the lifespan."""
    settings = PaymentSettings()
    configure_logging(
        settings.SERVICE_NAME,
        settings.VERSION,
        settings.POD_NAME,
        settings.LOG_LEVEL,
        settings.LOG_FILE or None,
    )
    return _build(settings, _env_lifespan(settings))


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app_from_env()
    raise AttributeError(name)
