"""GET /v1/trains and GET /v1/trains/{train_id}."""

from __future__ import annotations

from fastapi import APIRouter
from tatkal_contracts.booking import TrainOut

from booking_api.api.deps import ContainerDep
from booking_api.domain.errors import TrainNotFound

router = APIRouter(prefix="/v1/trains", tags=["trains"])


@router.get("", response_model=list[TrainOut])
async def list_trains(container: ContainerDep) -> list[TrainOut]:
    now = container.clock.now()
    return [t.train.to_out(t.seats_left, now) for t in await container.store.list_trains()]


@router.get("/{train_id}", response_model=TrainOut)
async def get_train(train_id: str, container: ContainerDep) -> TrainOut:
    train = await container.store.get_train(train_id)
    if train is None:
        raise TrainNotFound(train_id)
    counts = await container.store.count_by_status(train_id)
    return train.to_out(counts.available, container.clock.now())
