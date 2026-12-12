"""POST /v1/bookings and GET /v1/bookings/{booking_id} (plan §5.5)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from tatkal_common.errors import ApiError
from tatkal_contracts.booking import BookingRequest, BookingResponse
from tatkal_contracts.errors import ErrorCode

from booking_api.api.deps import (
    AdmissionTokenDep,
    ClientIpDep,
    ContainerDep,
    IdempotencyKeyDep,
    UserIdDep,
)
from booking_api.domain.models import BookCommand

router = APIRouter(prefix="/v1/bookings", tags=["bookings"])

OptionalHeader = Annotated[str | None, Header()]


@router.post(
    "",
    status_code=201,
    response_model=BookingResponse,
    responses={402: {}, 403: {}, 409: {}, 422: {}, 425: {}, 503: {}},
)
async def create_booking(
    body: BookingRequest,
    request: Request,
    container: ContainerDep,
    user_id: UserIdDep,
    idempotency_key: IdempotencyKeyDep,
    token: AdmissionTokenDep,
    client_ip: ClientIpDep,
    user_agent: OptionalHeader = None,
    x_sim_actor: OptionalHeader = None,
    x_mock_outcome: OptionalHeader = None,
) -> JSONResponse:
    settings = container.settings
    if settings.CHAOS_ERROR_RATE > 0 and container.chaos.random() < settings.CHAOS_ERROR_RATE:
        # Demo only (break_release.sh): fail before any side effect.
        raise ApiError(ErrorCode.INTERNAL, 500, "chaos: injected failure", retryable=True)
    outcome = await container.service.book(
        BookCommand(
            user_id=user_id,
            idempotency_key=idempotency_key,
            admission_token=token,
            request=body,
            client_ip=client_ip,
            request_id=getattr(request.state, "request_id", "") or "",
            user_agent=user_agent,
            sim_actor=x_sim_actor,
            mock_outcome=x_mock_outcome if settings.FORWARD_MOCK_HEADERS else None,
        )
    )
    headers = dict(outcome.headers)
    if outcome.replayed:
        headers["Idempotent-Replay"] = "true"
    return JSONResponse(outcome.body, status_code=outcome.status_code, headers=headers)


@router.get("/{booking_id}", response_model=BookingResponse)
async def get_booking(
    booking_id: UUID, container: ContainerDep, user_id: UserIdDep
) -> BookingResponse:
    booking = await container.service.get(booking_id, user_id)
    return booking.to_response()
