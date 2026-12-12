"""POST /v1/score and GET /v1/model (plan §5.5)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from tatkal_common.errors import ApiError
from tatkal_contracts.bot import BotScoreRequest, BotScoreResponse
from tatkal_contracts.errors import ErrorCode

from bot_detector.container import Container
from bot_detector.scoring import ModelNotLoaded

router = APIRouter(prefix="/v1", tags=["score"])


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]

_NOT_LOADED = ApiError(
    ErrorCode.DEPENDENCY_UNAVAILABLE, 503, "bot model is not loaded yet", retryable=True
)


@router.post("/score", response_model=BotScoreResponse)
async def score(body: BotScoreRequest, container: ContainerDep) -> BotScoreResponse:
    try:
        return await container.scoring.score(body)
    except ModelNotLoaded:
        raise _NOT_LOADED from None


@router.get("/model")
async def model(container: ContainerDep) -> dict[str, Any]:
    if container.holder.model is None:
        raise _NOT_LOADED
    return container.holder.model.metadata.model_dump(mode="json")
