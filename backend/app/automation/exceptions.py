"""Normalized automation execution exceptions and HTTP status mapping."""

from fastapi import status

from app.core.constants import ExecutionErrorCode
from app.core.exceptions import AppException
from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)

_EXECUTION_HTTP_STATUS: dict[ExecutionErrorCode, int] = {
    ExecutionErrorCode.EXECUTION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    ExecutionErrorCode.PLAN_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    ExecutionErrorCode.PLAN_ALREADY_RUNNING: status.HTTP_409_CONFLICT,
    ExecutionErrorCode.EXECUTION_ALREADY_EXISTS: status.HTTP_409_CONFLICT,
    ExecutionErrorCode.TOOL_DISABLED: status.HTTP_403_FORBIDDEN,
    ExecutionErrorCode.AUTHORIZATION_FAILED: status.HTTP_403_FORBIDDEN,
    ExecutionErrorCode.APPROVAL_REQUIRED: status.HTTP_403_FORBIDDEN,
    ExecutionErrorCode.APPROVAL_INVALID: status.HTTP_403_FORBIDDEN,
    ExecutionErrorCode.APPROVAL_ALREADY_CONSUMED: status.HTTP_403_FORBIDDEN,
    ExecutionErrorCode.POLICY_BLOCKED: status.HTTP_403_FORBIDDEN,
    ExecutionErrorCode.RETRY_NOT_ALLOWED: status.HTTP_403_FORBIDDEN,
    ExecutionErrorCode.PLAN_NOT_VALIDATED: _HTTP_422,
    ExecutionErrorCode.INVALID_EXECUTION_STATE: _HTTP_422,
    ExecutionErrorCode.TOOL_NOT_FOUND: _HTTP_422,
    ExecutionErrorCode.PARAMETER_VALIDATION_FAILED: _HTTP_422,
    ExecutionErrorCode.DEPENDENCY_FAILED: _HTTP_422,
    ExecutionErrorCode.EXECUTION_CANCELLED: _HTTP_422,
    ExecutionErrorCode.EXECUTION_INTERRUPTED: _HTTP_422,
    ExecutionErrorCode.EXECUTION_TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
    ExecutionErrorCode.STEP_EXECUTION_FAILED: status.HTTP_500_INTERNAL_SERVER_ERROR,
}


class ExecutionError(AppException):
    """Normalized exception raised across the automation execution engine."""

    def __init__(
        self,
        code: ExecutionErrorCode,
        message: str,
        *,
        details: dict[str, object] | None = None,
    ) -> None:
        safe_message = redact_sensitive_text(message)
        safe_details = sanitize_payload_for_audit(details) if details is not None else None
        super().__init__(
            safe_message,
            error_code=code.value,
            status_code=_EXECUTION_HTTP_STATUS.get(code, _HTTP_422),
            details=safe_details if isinstance(safe_details, dict) else None,
        )
        self.execution_error_code = code
