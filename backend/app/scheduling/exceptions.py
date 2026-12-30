"""Normalized exception hierarchy and HTTP status mapping for Phase 9 scheduling."""

from fastapi import status

from app.core.constants import SchedulerErrorCode
from app.core.exceptions import AppException
from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)

_SCHEDULER_HTTP_STATUS: dict[SchedulerErrorCode, int] = {
    SchedulerErrorCode.SCHEDULE_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    SchedulerErrorCode.DUPLICATE_SCHEDULE_NAME: status.HTTP_409_CONFLICT,
    SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION: _HTTP_422,
    SchedulerErrorCode.INVALID_CRON_EXPRESSION: _HTTP_422,
    SchedulerErrorCode.INVALID_TIMEZONE: _HTTP_422,
    SchedulerErrorCode.AMBIGUOUS_LOCAL_TIME: _HTTP_422,
    SchedulerErrorCode.NONEXISTENT_LOCAL_TIME: _HTTP_422,
    SchedulerErrorCode.FREQUENCY_LIMIT_EXCEEDED: _HTTP_422,
    SchedulerErrorCode.INVALID_SCHEDULE_TRANSITION: status.HTTP_409_CONFLICT,
    SchedulerErrorCode.PLAN_NOT_ELIGIBLE: _HTTP_422,
    SchedulerErrorCode.EXECUTION_ALREADY_CLAIMED: status.HTTP_409_CONFLICT,
    SchedulerErrorCode.SCHEDULER_ALREADY_RUNNING: status.HTTP_409_CONFLICT,
    SchedulerErrorCode.SCHEDULER_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
    SchedulerErrorCode.RETRY_EXHAUSTED: status.HTTP_409_CONFLICT,
    SchedulerErrorCode.APPROVAL_EXPIRED: status.HTTP_403_FORBIDDEN,
}


class SchedulerError(AppException):
    """Normalized exception raised across scheduling validation, lifecycle, and execution."""

    def __init__(
        self,
        code: SchedulerErrorCode,
        message: str,
        *,
        details: dict[str, object] | None = None,
    ) -> None:
        safe_message = redact_sensitive_text(message)
        safe_details = sanitize_payload_for_audit(details) if details is not None else None
        super().__init__(
            safe_message,
            error_code=code.value,
            status_code=_SCHEDULER_HTTP_STATUS.get(code, _HTTP_422),
            details=safe_details if isinstance(safe_details, dict) else None,
        )
        self.scheduler_error_code = code
