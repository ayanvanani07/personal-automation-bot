"""Normalized exception hierarchy for Windows desktop and filesystem tools."""

from fastapi import status

from app.core.constants import WindowsErrorCode
from app.core.exceptions import AppException
from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)

_WINDOWS_HTTP_STATUS: dict[WindowsErrorCode, int] = {
    WindowsErrorCode.UNSUPPORTED_PLATFORM: status.HTTP_501_NOT_IMPLEMENTED,
    WindowsErrorCode.APPLICATION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    WindowsErrorCode.WINDOW_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    WindowsErrorCode.PROCESS_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    WindowsErrorCode.DIRECTORY_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    WindowsErrorCode.EXECUTABLE_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    WindowsErrorCode.APPLICATION_NOT_REGISTERED: status.HTTP_403_FORBIDDEN,
    WindowsErrorCode.PROTECTED_PROCESS: status.HTTP_403_FORBIDDEN,
    WindowsErrorCode.PROCESS_ACCESS_DENIED: status.HTTP_403_FORBIDDEN,
    WindowsErrorCode.FILESYSTEM_ACCESS_DENIED: status.HTTP_403_FORBIDDEN,
    WindowsErrorCode.FILE_OPERATION_CONFLICT: status.HTTP_409_CONFLICT,
    WindowsErrorCode.DESKTOP_SESSION_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
    WindowsErrorCode.WINDOW_IDENTITY_CHANGED: _HTTP_422,
    WindowsErrorCode.INPUT_VALIDATION_FAILED: _HTTP_422,
    WindowsErrorCode.INVALID_SCREEN_COORDINATES: _HTTP_422,
    WindowsErrorCode.OPERATION_CANCELLED: _HTTP_422,
    WindowsErrorCode.APPLICATION_LAUNCH_FAILED: status.HTTP_500_INTERNAL_SERVER_ERROR,
    WindowsErrorCode.WINDOW_OPERATION_FAILED: status.HTTP_500_INTERNAL_SERVER_ERROR,
}


class WindowsAutomationError(AppException):
    """Normalized error raised by Windows desktop and enhanced filesystem modules."""

    def __init__(
        self,
        code: WindowsErrorCode,
        message: str,
        *,
        details: dict[str, object] | None = None,
    ) -> None:
        safe_message = redact_sensitive_text(message)
        safe_details = sanitize_payload_for_audit(details) if details is not None else None
        super().__init__(
            safe_message,
            error_code=code.value,
            status_code=_WINDOWS_HTTP_STATUS.get(code, _HTTP_422),
            details=safe_details if isinstance(safe_details, dict) else None,
        )
        self.windows_error_code = code
