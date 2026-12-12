"""HTTP BotScorer with a hard timeout; any failure returns None (fail-open, plan D9/R4)."""

from __future__ import annotations

import httpx
from tatkal_contracts.bot import BotScoreRequest, BotScoreResponse

from booking_api.domain.models import BotVerdict


class HttpBotScorer:
    def __init__(self, client: httpx.AsyncClient, base_url: str, timeout_ms: int = 100) -> None:
        self._client = client
        self._url = f"{base_url.rstrip('/')}/v1/score"
        self._timeout = httpx.Timeout(timeout_ms / 1000)

    async def score(self, req: BotScoreRequest) -> BotVerdict | None:
        try:
            resp = await self._client.post(
                self._url, json=req.model_dump(mode="json"), timeout=self._timeout
            )
            if resp.status_code != 200:
                return None
            body = BotScoreResponse.model_validate(resp.json())
        except (httpx.HTTPError, ValueError):
            return None
        return BotVerdict(
            is_bot=body.is_bot,
            probability=body.bot_probability,
            threshold=body.threshold,
            model_version=body.model_version,
            reasons=tuple(body.reasons),
        )
