"""Queue-service contracts: waiting-room status, stats and admission-token claims (plan §5.5)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel

ADMISSION_ISSUER = "tatkalguard-queue"
ADMISSION_ALGORITHM = "HS256"


class QueueState(StrEnum):
    WAITING = "WAITING"
    ADMITTED = "ADMITTED"
    NOT_IN_QUEUE = "NOT_IN_QUEUE"


class QueueStatus(BaseModel):
    """WAITING carries position/queue_length/opens_at/eta_s; ADMITTED carries the token.
    Serialise with ``model_dump(exclude_none=True)``."""

    state: QueueState
    position: int | None = None
    queue_length: int | None = None
    opens_at: datetime | None = None
    eta_s: int | None = None
    admission_token: str | None = None
    expires_at: datetime | None = None


class QueueStats(BaseModel):
    queue_length: int
    admitted_total: int
    admit_rate_per_sec: float
    opens_at: datetime


class AdmissionClaims(BaseModel):
    iss: str
    sub: str
    train_id: str
    jti: str
    iat: int
    exp: int
