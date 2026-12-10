from typing import Any

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .logging_config import request_id_ctx


class DomainError(Exception):
    """Base domain exception mapped to structured JSON error envelopes."""

    status_code: int = 400
    error_code: str = "DOMAIN_ERROR"

    def __init__(self, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(DomainError):
    """Raised when a requested domain entity does not exist."""

    status_code = 404
    error_code = "NOT_FOUND"


class ValidationFailure(DomainError):
    """Raised when business-rule input validation fails."""

    status_code = 400
    error_code = "VALIDATION_FAILURE"


class AuthorizationFailure(DomainError):
    """Raised when an actor lacks role or facility permission."""

    status_code = 403
    error_code = "FORBIDDEN"


class ReservationConflict(DomainError):
    """Raised when concurrent approval, stale state, or stock shortage blocks an action."""

    status_code = 409
    error_code = "RESERVATION_CONFLICT"


class RateLimitExceeded(DomainError):
    """Raised when a client exceeds the configured request rate limit."""

    status_code = 429
    error_code = "RATE_LIMIT_EXCEEDED"


def error_envelope(code: str, message: str, details: Any = None) -> dict[str, Any]:
    """Build a consistent error response envelope preserving `detail` compatibility."""
    return {
        "detail": message,
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id_ctx.get(),
        },
    }


async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
    """Handle DomainError subclasses cleanly."""
    return JSONResponse(
        status_code=exc.status_code,
        content=error_envelope(exc.error_code, exc.message, exc.details),
    )


async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    """Wrap FastAPI HTTPExceptions in the standard error envelope."""
    return JSONResponse(
        status_code=exc.status_code,
        content=error_envelope(f"HTTP_{exc.status_code}", str(exc.detail)),
    )


async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Wrap Pydantic/FastAPI 422 validation errors in the standard error envelope."""
    return JSONResponse(
        status_code=422,
        content=error_envelope("VALIDATION_ERROR", "Request validation failed", exc.errors()),
    )


async def unhandled_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
    """Catch-all handler ensuring internal stack traces never leak to clients."""
    return JSONResponse(
        status_code=500,
        content=error_envelope("INTERNAL_ERROR", "An internal server error occurred."),
    )
