"""Admin endpoints guarded by X-Admin-Key (plan §5.5)."""

from __future__ import annotations

from fastapi import APIRouter, Response
from tatkal_common.errors import ApiError
from tatkal_contracts.booking import CreateTrainRequest, InvariantReport, TrainOut
from tatkal_contracts.errors import ErrorCode

from booking_api.api.deps import AdminDep, ContainerDep
from booking_api.domain.errors import TrainNotFound

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.post("/trains", status_code=201, response_model=TrainOut)
async def create_train(body: CreateTrainRequest, container: ContainerDep, _: AdminDep) -> TrainOut:
    train = await container.store.create_train(body)
    return train.to_out(train.total_seats, container.clock.now())


@router.get("/invariants", response_model=InvariantReport)
async def invariants(container: ContainerDep, _: AdminDep) -> InvariantReport:
    return InvariantReport.from_trains(await container.store.invariants())


@router.post("/trains/{train_id}/reset", status_code=204)
async def reset_train(train_id: str, container: ContainerDep, _: AdminDep) -> Response:
    if not container.settings.ALLOW_ADMIN_RESET:
        raise ApiError(ErrorCode.ADMIN_UNAUTHORIZED, 403, "reset is disabled in this environment")
    if await container.store.get_train(train_id) is None:
        raise TrainNotFound(train_id)
    await container.store.reset_train(train_id)
    return Response(status_code=204)
