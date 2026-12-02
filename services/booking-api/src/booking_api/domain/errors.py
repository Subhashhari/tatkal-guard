"""Domain exceptions. The API layer maps ``DomainError`` to the HTTP error envelope."""

from __future__ import annotations

from typing import Any

from tatkal_contracts.errors import ErrorBody, ErrorCode, ErrorEnvelope


class DomainError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        status: int,
        message: str,
        retryable: bool = False,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.retryable = retryable
        self.headers = headers or {}


class AdmissionInvalid(DomainError):
    def __init__(self, message: str = "admission token is invalid or expired") -> None:
        super().__init__(ErrorCode.ADMISSION_INVALID, 401, message)


class TrainNotFound(DomainError):
    def __init__(self, train_id: str) -> None:
        super().__init__(ErrorCode.TRAIN_NOT_FOUND, 404, f"train {train_id} does not exist")


class BookingNotFound(DomainError):
    def __init__(self, booking_id: object) -> None:
        super().__init__(ErrorCode.BOOKING_NOT_FOUND, 404, f"booking {booking_id} not found")


class TrainAlreadyExists(DomainError):
    def __init__(self, train_id: str) -> None:
        super().__init__(ErrorCode.TRAIN_EXISTS, 409, f"train {train_id} already exists")


class PaymentUnavailable(Exception):
    """Raised by PaymentClient adapters when the payment service cannot be reached."""


def error_body(
    code: ErrorCode, message: str, retryable: bool = False, request_id: str | None = None
) -> dict[str, Any]:
    envelope = ErrorEnvelope(
        error=ErrorBody(code=code, message=message, retryable=retryable, request_id=request_id)
    )
    return envelope.model_dump(mode="json")
