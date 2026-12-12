"""ScoringService: telemetry + rate signals -> features -> model -> verdict (plan §4.3)."""

from __future__ import annotations

from tatkal_botfeatures import extract
from tatkal_common.clock import Clock
from tatkal_common.logging import get_logger
from tatkal_contracts.bot import BotScoreRequest, BotScoreResponse
from tatkal_contracts.events import LogEvent

from bot_detector.model import ModelHolder
from bot_detector.rate_counter import RateCounter


class ModelNotLoaded(Exception):
    pass


class ScoringService:
    def __init__(self, rates: RateCounter, holder: ModelHolder, clock: Clock) -> None:
        self._rates = rates
        self._holder = holder
        self._clock = clock
        self._log = get_logger()

    async def score(self, req: BotScoreRequest) -> BotScoreResponse:
        model = self._holder.model
        if model is None:
            raise ModelNotLoaded
        stats = await self._rates.record_and_get(req.client_ip, req.user_id, self._clock.now())
        probability, reasons = model.predict(extract(req, stats))
        is_bot = probability >= model.threshold
        self._log.info(
            LogEvent.BOT_SCORED.value,
            request_id=req.request_id,
            user_id=req.user_id,
            train_id=req.train_id,
            client_ip=req.client_ip,
            bot_probability=round(probability, 4),
            is_bot=is_bot,
            reasons=reasons,
            model_version=model.version,
        )
        return BotScoreResponse(
            bot_probability=probability,
            is_bot=is_bot,
            threshold=model.threshold,
            model_version=model.version,
            reasons=reasons,
        )
