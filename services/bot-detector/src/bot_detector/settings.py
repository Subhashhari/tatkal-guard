"""bot-detector settings (plan §5.7)."""

from __future__ import annotations

from pydantic import Field
from tatkal_common.settings import BaseServiceSettings


class BotSettings(BaseServiceSettings):
    SERVICE_NAME: str = "bot-detector"
    REDIS_URL: str = "redis://localhost:6379/0"
    MODEL_DIR: str = "/app/model"
    MODEL_RETRY_INTERVAL_S: float = Field(default=5.0, gt=0)
