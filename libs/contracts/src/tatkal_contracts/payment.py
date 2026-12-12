"""Payment-mock contracts (plan §5.5)."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from tatkal_contracts.types import UserId


class PaymentStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class ChargeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    booking_id: UUID
    user_id: UserId
    amount_paise: int = Field(gt=0)


class ChargeResponse(BaseModel):
    payment_id: str
    status: PaymentStatus
    idempotent_replay: bool = False
