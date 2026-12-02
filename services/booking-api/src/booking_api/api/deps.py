"""Request-scoped dependencies: container, user id, idempotency key, client IP, admin key."""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, Header, Request
from tatkal_common.errors import ApiError
from tatkal_contracts.errors import ErrorCode
from tatkal_contracts.types import IDEMPOTENCY_KEY_MAX, IDEMPOTENCY_KEY_MIN, USER_ID_PATTERN

from booking_api.container import Container


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]
UserIdDep = Annotated[str, Header(alias="X-User-Id", pattern=USER_ID_PATTERN)]
IdempotencyKeyDep = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=IDEMPOTENCY_KEY_MIN, max_length=IDEMPOTENCY_KEY_MAX),
]


def get_client_ip(request: Request, container: ContainerDep) -> str:
    """First X-Forwarded-For entry (set by nginx/ingress); X-Sim-Client-Ip when the simulator is
    trusted (plan §5.5); else the socket peer."""
    if container.settings.TRUST_SIM_CLIENT_IP:
        sim = request.headers.get("x-sim-client-ip", "").strip()
        if sim:
            return sim[:64]
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first[:64]
    return request.client.host if request.client else "unknown"


ClientIpDep = Annotated[str, Depends(get_client_ip)]


def get_admission_token(authorization: Annotated[str | None, Header()] = None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(ErrorCode.ADMISSION_INVALID, 401, "missing admission token")
    return authorization[7:].strip()


AdmissionTokenDep = Annotated[str, Depends(get_admission_token)]


def require_admin(
    container: ContainerDep, x_admin_key: Annotated[str | None, Header()] = None
) -> None:
    expected = container.settings.ADMIN_API_KEY
    if not expected or not x_admin_key or not hmac.compare_digest(x_admin_key, expected):
        raise ApiError(ErrorCode.ADMIN_UNAUTHORIZED, 403, "admin key required")


AdminDep = Annotated[None, Depends(require_admin)]
