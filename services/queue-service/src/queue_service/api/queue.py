"""Waiting-room endpoints (plan §5.5)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from tatkal_contracts.queue import QueueState, QueueStats, QueueStatus
from tatkal_contracts.types import USER_ID_PATTERN

from queue_service.container import Container

router = APIRouter(prefix="/v1/queue", tags=["queue"])


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]
UserIdDep = Annotated[str, Header(alias="X-User-Id", pattern=USER_ID_PATTERN)]


def client_ip(request: Request, container: ContainerDep) -> str:
    if container.settings.TRUST_SIM_CLIENT_IP:
        sim = request.headers.get("x-sim-client-ip", "").strip()
        if sim:
            return sim[:64]
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    return request.client.host if request.client else "unknown"


def _respond(status: QueueStatus) -> JSONResponse:
    code = 202 if status.state is QueueState.WAITING else 200
    return JSONResponse(status.model_dump(mode="json", exclude_none=True), status_code=code)


@router.post("/{train_id}/join", status_code=202, responses={200: {}, 404: {}, 425: {}, 429: {}})
async def join(
    train_id: str,
    container: ContainerDep,
    user_id: UserIdDep,
    ip: Annotated[str, Depends(client_ip)],
) -> JSONResponse:
    return _respond(await container.service.join(train_id, user_id, ip))


@router.get("/{train_id}/status", responses={202: {}, 404: {}})
async def status(train_id: str, container: ContainerDep, user_id: UserIdDep) -> JSONResponse:
    return _respond(await container.service.status(train_id, user_id))


@router.get("/{train_id}/stats", response_model=QueueStats)
async def stats(train_id: str, container: ContainerDep) -> QueueStats:
    return await container.service.stats(train_id)
