"""Liveness, readiness and version endpoints shared by every service."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Protocol

from fastapi import APIRouter
from fastapi.responses import JSONResponse

READY_CHECK_TIMEOUT_S = 1.0


class HealthCheck(Protocol):
    async def __call__(self) -> bool: ...


async def _run_check(check: HealthCheck) -> bool:
    try:
        return bool(await asyncio.wait_for(check(), timeout=READY_CHECK_TIMEOUT_S))
    except Exception:
        return False


def build_health_router(
    ready_checks: Mapping[str, HealthCheck],
    version_info: Mapping[str, str],
    failure_reasons: Mapping[str, str] | None = None,
) -> APIRouter:
    """``GET /health/live`` (always 200), ``GET /health/ready`` (200 or 503 naming the failing
    checks in ``reason``; ``failure_reasons`` maps a check name to a custom reason) and
    ``GET /version`` (``version_info`` is read on every request, so it may be dynamic)."""
    reasons = dict(failure_reasons or {})
    router = APIRouter(tags=["health"])

    @router.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/health/ready")
    async def ready() -> JSONResponse:
        names = list(ready_checks)
        results = await asyncio.gather(*(_run_check(ready_checks[n]) for n in names))
        checks = dict(zip(names, results, strict=True))
        failing = [n for n, passed in checks.items() if not passed]
        if failing:
            return JSONResponse(
                {
                    "status": "unavailable",
                    "reason": ",".join(reasons.get(n, n) for n in failing),
                    "checks": checks,
                },
                status_code=503,
            )
        return JSONResponse({"status": "ok", "checks": checks})

    @router.get("/version")
    async def version() -> dict[str, str]:
        return dict(version_info)

    return router
