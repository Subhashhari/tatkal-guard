"""Error codes and the error envelope returned by every service (plan §5.4)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    ADMISSION_INVALID = "ADMISSION_INVALID"
    PAYMENT_FAILED = "PAYMENT_FAILED"
    BOT_SUSPECTED = "BOT_SUSPECTED"
    ADMIN_UNAUTHORIZED = "ADMIN_UNAUTHORIZED"
    TRAIN_NOT_FOUND = "TRAIN_NOT_FOUND"
    BOOKING_NOT_FOUND = "BOOKING_NOT_FOUND"
    NOT_FOUND = "NOT_FOUND"
    TRAIN_EXISTS = "TRAIN_EXISTS"
    SOLD_OUT = "SOLD_OUT"
    SEATS_EXHAUSTED = "SEATS_EXHAUSTED"
    REQUEST_IN_PROGRESS = "REQUEST_IN_PROGRESS"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    BOOKING_NOT_OPEN = "BOOKING_NOT_OPEN"
    QUEUE_NOT_OPEN = "QUEUE_NOT_OPEN"
    RATE_LIMITED = "RATE_LIMITED"
    INTERNAL = "INTERNAL"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str
    retryable: bool = False
    request_id: str | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody
