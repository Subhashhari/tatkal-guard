"""API errors and the FastAPI handlers that render the error envelope (plan §5.4)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from tatkal_contracts.errors import ErrorBody, ErrorCode, ErrorEnvelope

from tatkal_common.logging import get_logger


class ApiError(Exception):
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


def request_id_of(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return rid if isinstance(rid, str) else request.headers.get("x-request-id")


def error_response(
    request: Request,
    code: ErrorCode,
    status: int,
    message: str,
    retryable: bool = False,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorEnvelope(
        error=ErrorBody(
            code=code, message=message, retryable=retryable, request_id=request_id_of(request)
        )
    )
    return JSONResponse(body.model_dump(mode="json"), status_code=status, headers=headers)


async def _api_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):  # pragma: no cover - registered for ApiError only
        raise exc
    return error_response(request, exc.code, exc.status, exc.message, exc.retryable, exc.headers)


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # pragma: no cover
        raise exc
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(p) for p in first.get("loc", ()))
    message = f"{loc}: {first.get('msg', 'invalid request')}" if loc else "invalid request"
    return error_response(request, ErrorCode.VALIDATION_ERROR, 400, message)


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):  # pragma: no cover
        raise exc
    code = ErrorCode.NOT_FOUND if exc.status_code == 404 else ErrorCode.VALIDATION_ERROR
    if exc.status_code >= 500:
        code = ErrorCode.INTERNAL
    return error_response(request, code, exc.status_code, str(exc.detail))


async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
    get_logger().error("unhandled_exception", error=type(exc).__name__, exc_info=exc)
    return error_response(request, ErrorCode.INTERNAL, 500, "internal error", retryable=True)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unhandled)
