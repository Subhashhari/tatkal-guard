"""Client idempotency (plan D4a): request fingerprint and the decision returned by ``begin``."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from uuid import UUID

from tatkal_contracts.booking import BookingRequest

IDEMPOTENCY_LOCK_S = 30


class DecisionKind(StrEnum):
    NEW = "NEW"
    IN_PROGRESS = "IN_PROGRESS"
    REPLAY = "REPLAY"
    MISMATCH = "MISMATCH"


@dataclass(frozen=True)
class IdempotencyDecision:
    kind: DecisionKind
    status_code: int | None = None
    body: dict[str, Any] = field(default_factory=dict)
    booking_id: UUID | None = None

    @classmethod
    def new(cls) -> IdempotencyDecision:
        return cls(DecisionKind.NEW)

    @classmethod
    def in_progress(cls) -> IdempotencyDecision:
        return cls(DecisionKind.IN_PROGRESS)

    @classmethod
    def mismatch(cls) -> IdempotencyDecision:
        return cls(DecisionKind.MISMATCH)

    @classmethod
    def replay(
        cls, status_code: int, body: dict[str, Any], booking_id: UUID | None = None
    ) -> IdempotencyDecision:
        return cls(DecisionKind.REPLAY, status_code, body, booking_id)


def request_hash(request: BookingRequest) -> str:
    """sha256 of the canonical JSON body (train_id is part of the body)."""
    canonical = json.dumps(
        request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
