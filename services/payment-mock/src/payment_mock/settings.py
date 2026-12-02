"""payment-mock settings (plan §5.7)."""

from __future__ import annotations

from pydantic import Field
from tatkal_common.settings import BaseServiceSettings


class PaymentSettings(BaseServiceSettings):
    SERVICE_NAME: str = "payment-mock"
    REDIS_URL: str = "redis://localhost:6379/0"
    PAYMENT_LATENCY_MS: int = Field(default=50, ge=0)
    PAYMENT_FAILURE_RATE: float = Field(default=0.0, ge=0.0, le=1.0)
    PAYMENT_SEED: str = ""
    MOCK_ALLOW_FORCED_OUTCOME: bool = False

    def seed(self) -> int | None:
        return int(self.PAYMENT_SEED) if self.PAYMENT_SEED.strip() else None
