"""booking-api settings (plan §5.7)."""

from __future__ import annotations

from pydantic import Field
from tatkal_common.settings import BaseServiceSettings

from booking_api.domain.models import BookingPolicy, BotCheckMode


class BookingSettings(BaseServiceSettings):
    SERVICE_NAME: str = "booking-api"
    DATABASE_URL: str = "postgresql+asyncpg://tatkal:tatkal@localhost:5432/tatkal"
    BOT_DETECTOR_URL: str = "http://bot-detector:8002"
    PAYMENT_URL: str = "http://payment-mock:8003"
    ADMISSION_SIGNING_KEY: str = ""
    ADMIN_API_KEY: str = ""
    BOT_CHECK_MODE: BotCheckMode = BotCheckMode.ENFORCE
    BOT_CHECK_TIMEOUT_MS: int = Field(default=100, gt=0)
    HOLD_TTL_S: int = Field(default=300, gt=0)
    PAYMENT_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=10)
    PAYMENT_TIMEOUT_MS: int = Field(default=2000, gt=0)
    ALLOW_ADMIN_RESET: bool = False
    TRUST_SIM_CLIENT_IP: bool = False
    SIM_LABEL_LOGGING: bool = False
    FORWARD_MOCK_HEADERS: bool = False
    CHAOS_ERROR_RATE: float = Field(default=0.0, ge=0.0, le=1.0)
    DB_POOL_SIZE: int = Field(default=20, ge=1)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0)
    SWEEP_INTERVAL_S: float = Field(default=5.0, gt=0)
    INVENTORY_INTERVAL_S: float = Field(default=2.0, gt=0)

    def policy(self) -> BookingPolicy:
        return BookingPolicy(
            bot_check_mode=self.BOT_CHECK_MODE,
            hold_ttl_s=self.HOLD_TTL_S,
            sim_label_logging=self.SIM_LABEL_LOGGING,
        )
