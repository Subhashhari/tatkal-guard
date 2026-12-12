"""queue-service settings (plan §5.7)."""

from __future__ import annotations

from pydantic import Field
from tatkal_common.settings import BaseServiceSettings

from queue_service.domain.service import QueuePolicy


class QueueSettings(BaseServiceSettings):
    SERVICE_NAME: str = "queue-service"
    REDIS_URL: str = "redis://localhost:6379/0"
    BOOKING_API_URL: str = "http://booking-api:8000"
    ADMISSION_SIGNING_KEY: str = ""
    ADMISSION_TTL_S: int = Field(default=300, gt=0)
    ADMIT_RATE_PER_SEC: float = Field(default=50.0, gt=0)
    QUEUE_PREOPEN_MINUTES: int = Field(default=15, ge=0)
    JOIN_RATE_LIMIT_PER_IP: int = Field(default=20, ge=1)
    TRUST_SIM_CLIENT_IP: bool = False
    ADMIT_INTERVAL_S: float = Field(default=0.2, gt=0)
    SNAPSHOT_INTERVAL_S: float = Field(default=2.0, gt=0)

    def policy(self) -> QueuePolicy:
        return QueuePolicy(
            admit_rate_per_sec=self.ADMIT_RATE_PER_SEC,
            preopen_minutes=self.QUEUE_PREOPEN_MINUTES,
            join_rate_limit_per_ip=self.JOIN_RATE_LIMIT_PER_IP,
        )
