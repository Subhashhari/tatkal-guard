"""Pure-ASGI middleware: request-id propagation and the ``http_request`` access log.

Pure ASGI (not BaseHTTPMiddleware) keeps per-request overhead low under surge load.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from tatkal_contracts.events import LogEvent

from tatkal_common.logging import get_logger

REQUEST_ID_HEADER = b"x-request-id"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SKIP_ACCESS_LOG_PREFIXES = ("/health/",)


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            decoded: str = value.decode("latin-1")
            return decoded
    return None


class RequestIdMiddleware:
    """Reuse a valid incoming ``X-Request-Id`` or mint one; echo it back and bind it to logs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = _header(scope, REQUEST_ID_HEADER)
        request_id = (
            incoming if incoming and _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        )
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [h for h in message.get("headers", []) if h[0] != REQUEST_ID_HEADER]
                headers.append((REQUEST_ID_HEADER, request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            await self.app(scope, receive, send_with_header)


class AccessLogMiddleware:
    """Emit ``event=http_request`` with status_code, latency_ms and the route template."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._log = get_logger()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith(_SKIP_ACCESS_LOG_PREFIXES):
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status: dict[str, int] = {"code": 500}

        async def capture(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            self._log.info(
                LogEvent.HTTP_REQUEST.value,
                method=scope.get("method"),
                path=_route_template(scope),
                status_code=status["code"],
                latency_ms=round((time.perf_counter() - start) * 1000, 2),
            )


def _route_template(scope: Scope) -> str:
    route: Any = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "<unmatched>"
