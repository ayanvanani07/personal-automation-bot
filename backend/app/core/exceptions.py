"""Custom exception hierarchy and FastAPI exception handlers."""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.schemas.common import ErrorResponse
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


class AppException(Exception):
    """Base application error rendered into a structured JSON error payload."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "application_error",
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code
        self.details = details


class ConfigurationError(AppException):
    """Raised when application configuration is invalid."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            error_code="configuration_error",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            details=details,
        )


class DatabaseInitializationError(AppException):
    """Raised when the database cannot be initialized or verified."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            error_code="database_initialization_error",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            details=details,
        )


class DatabaseError(AppException):
    """Raised when a persistence operation fails."""

    def __init__(self, message: str = "A database operation failed.") -> None:
        super().__init__(
            message,
            error_code="database_error",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            details=None,
        )


class NotFoundError(AppException):
    """Raised when a requested domain record does not exist."""

    def __init__(self, resource: str, identifier: object) -> None:
        super().__init__(
            f"{resource} '{identifier}' was not found.",
            error_code="not_found",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"resource": resource, "identifier": str(identifier)},
        )


class ConflictError(AppException):
    """Raised when creating or updating a record violates uniqueness."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            error_code="conflict",
            status_code=status.HTTP_409_CONFLICT,
            details=details,
        )


_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)


class DomainValidationError(AppException):
    """Raised when input violates domain validation rules."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            error_code="validation_error",
            status_code=_HTTP_422,
            details=details,
        )


class InvalidStateTransitionError(AppException):
    """Raised when a state transition is disallowed by domain rules."""

    def __init__(self, current_state: str, target_state: str) -> None:
        super().__init__(
            f"Invalid state transition from '{current_state}' to '{target_state}'.",
            error_code="invalid_state_transition",
            status_code=_HTTP_422,
            details={"current_state": current_state, "target_state": target_state},
        )


class PermissionDeniedError(AppException):
    """Raised when security policy denies an operation."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            error_code="permission_denied",
            status_code=status.HTTP_403_FORBIDDEN,
            details=details,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach global exception handlers to the FastAPI instance."""

    @app.exception_handler(AppException)
    async def handle_app_exception(_: Request, exc: AppException) -> JSONResponse:
        payload = ErrorResponse(
            error=exc.error_code,
            message=exc.message,
            details=exc.details,
            timestamp=utc_now(),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(mode="json"),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_exception(
        _: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        payload = ErrorResponse(
            error="validation_error",
            message="Request validation failed.",
            details={"errors": errors},
            timestamp=utc_now(),
        )
        return JSONResponse(
            status_code=_HTTP_422,
            content=payload.model_dump(mode="json"),
        )

    @app.exception_handler(IntegrityError)
    async def handle_integrity_error(_: Request, exc: IntegrityError) -> JSONResponse:
        logger.warning("Database integrity constraint error: %s", exc.__class__.__name__)
        payload = ErrorResponse(
            error="database_conflict",
            message="Operation conflicts with existing database constraints.",
            details=None,
            timestamp=utc_now(),
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=payload.model_dump(mode="json"),
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_sqlalchemy_error(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error("Database execution error: %s", exc.__class__.__name__)
        payload = ErrorResponse(
            error="database_error",
            message="A database error occurred while processing the request.",
            details=None,
            timestamp=utc_now(),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=payload.model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled application error: %s", exc.__class__.__name__)
        payload = ErrorResponse(
            error="internal_server_error",
            message="An unexpected internal error occurred.",
            details=None,
            timestamp=utc_now(),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=payload.model_dump(mode="json"),
        )
