"""POST /v1/payments and GET /v1/payments/{idempotency_key} (plan §5.5)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request
from tatkal_common.errors import ApiError
from tatkal_contracts.errors import ErrorCode
from tatkal_contracts.payment import ChargeRequest, ChargeResponse

from payment_mock.container import Container
from payment_mock.domain.processor import IdempotencyKeyReused

router = APIRouter(prefix="/v1/payments", tags=["payments"])


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]
IdemKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]


@router.post("", status_code=201, response_model=ChargeResponse)
async def create_payment(
    body: ChargeRequest,
    container: ContainerDep,
    idempotency_key: IdemKey,
    x_mock_outcome: Annotated[str | None, Header(alias="X-Mock-Outcome")] = None,
) -> ChargeResponse:
    try:
        result = await container.processor.process(body, idempotency_key, x_mock_outcome)
    except IdempotencyKeyReused as exc:
        raise ApiError(
            ErrorCode.IDEMPOTENCY_KEY_REUSED,
            422,
            "Idempotency-Key was already used with a different request body",
        ) from exc
    return ChargeResponse(
        payment_id=result.record.payment_id,
        status=result.record.status,
        idempotent_replay=result.replay,
    )


@router.get("/{idempotency_key}")
async def get_payment(idempotency_key: str, container: ContainerDep) -> dict[str, Any]:
    record = await container.processor.lookup(idempotency_key)
    if record is None:
        raise ApiError(ErrorCode.NOT_FOUND, 404, "no payment for this key")
    return {
        "payment_id": record.payment_id,
        "status": record.status.value,
        "booking_id": record.booking_id,
        "amount_paise": record.amount_paise,
        "created_at": record.created_at,
    }
