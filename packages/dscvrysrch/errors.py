"""Canonical error handling for DscvrySrch using discovery_contracts.APIError."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from packages.discovery_contracts.api_contracts import APIError, APIErrorCode
from packages.dscvrysrch.observability import get_trace_id

logger = logging.getLogger("dscvrysrch")

_STATUS_TO_CODE: dict[int, APIErrorCode] = {
    status.HTTP_400_BAD_REQUEST: APIErrorCode.INVALID_REQUEST,
    status.HTTP_401_UNAUTHORIZED: APIErrorCode.UNAUTHORIZED,
    status.HTTP_403_FORBIDDEN: APIErrorCode.FORBIDDEN,
    status.HTTP_404_NOT_FOUND: APIErrorCode.NOT_FOUND,
    status.HTTP_409_CONFLICT: APIErrorCode.CONFLICT,
    status.HTTP_422_UNPROCESSABLE_CONTENT: APIErrorCode.INVALID_REQUEST,
    status.HTTP_429_TOO_MANY_REQUESTS: APIErrorCode.RATE_LIMITED,
}


class DiscoveryServiceError(Exception):
    """Structured domain/service error mapped directly to APIError."""

    def __init__(
        self,
        code: APIErrorCode | str,
        message: str,
        *,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code: APIErrorCode | str = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        self.details = details or {}


def _error_response(
    *,
    code: APIErrorCode | str,
    message: str,
    status_code: int,
    retryable: bool = False,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    trace_id = get_trace_id()
    if isinstance(code, APIErrorCode):
        resolved_code = code
    else:
        try:
            resolved_code = APIErrorCode(code)
        except ValueError:
            resolved_code = _STATUS_TO_CODE.get(status_code, APIErrorCode.INVALID_REQUEST)
    envelope = APIError(
        code=resolved_code,
        message=message if len(message) >= 3 else f"Error: {message}",
        retryable=retryable,
        trace_id=trace_id,
        details=details or {},
    )
    return JSONResponse(
        status_code=status_code,
        content=envelope.model_dump(mode="json"),
        headers={"X-Trace-Id": trace_id},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach canonical APIError handlers to a FastAPI application."""

    @app.exception_handler(DiscoveryServiceError)
    async def handle_service_error(
        _request: Request,
        exc: DiscoveryServiceError,
    ) -> JSONResponse:
        return _error_response(
            code=exc.code,
            message=exc.message,
            status_code=exc.status_code,
            retryable=exc.retryable,
            details=exc.details,
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(
        _request: Request,
        exc: HTTPException,
    ) -> JSONResponse:
        code = _STATUS_TO_CODE.get(exc.status_code, APIErrorCode.INTERNAL_ERROR)
        message = str(exc.detail) if exc.detail else "HTTP error"
        return _error_response(
            code=code,
            message=message,
            status_code=exc.status_code,
            retryable=(
                exc.status_code >= 500 or exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return _error_response(
            code=APIErrorCode.INVALID_REQUEST,
            message="Request validation failed",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            retryable=False,
            details={"errors": exc.errors()},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request,
        exc: Exception,
    ) -> JSONResponse:
        logger.exception("Unhandled error in DscvrySrch: %s", exc)
        return _error_response(
            code=APIErrorCode.INTERNAL_ERROR,
            message="Internal server error",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            retryable=True,
        )
