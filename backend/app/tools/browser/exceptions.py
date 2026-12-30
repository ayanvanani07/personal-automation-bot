"""Normalized exception hierarchy and HTTP status mapping for Phase 8 Playwright automation."""

from fastapi import status

from app.core.constants import BrowserErrorCode
from app.core.exceptions import AppException
from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)

_BROWSER_HTTP_STATUS: dict[BrowserErrorCode, int] = {
    BrowserErrorCode.BROWSER_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
    BrowserErrorCode.PLAYWRIGHT_NOT_INSTALLED: status.HTTP_503_SERVICE_UNAVAILABLE,
    BrowserErrorCode.BROWSER_BINARY_NOT_FOUND: status.HTTP_503_SERVICE_UNAVAILABLE,
    BrowserErrorCode.SESSION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    BrowserErrorCode.PAGE_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    BrowserErrorCode.SESSION_LIMIT_REACHED: status.HTTP_429_TOO_MANY_REQUESTS,
    BrowserErrorCode.SESSION_DISCONNECTED: status.HTTP_409_CONFLICT,
    BrowserErrorCode.NAVIGATION_BLOCKED: status.HTTP_403_FORBIDDEN,
    BrowserErrorCode.PRIVATE_NETWORK_BLOCKED: status.HTTP_403_FORBIDDEN,
    BrowserErrorCode.REDIRECT_BLOCKED: status.HTTP_403_FORBIDDEN,
    BrowserErrorCode.APPROVAL_REQUIRED: status.HTTP_403_FORBIDDEN,
    BrowserErrorCode.DOWNLOAD_BLOCKED: status.HTTP_403_FORBIDDEN,
    BrowserErrorCode.UNSUPPORTED_FILE_TYPE: status.HTTP_403_FORBIDDEN,
    BrowserErrorCode.DOWNLOAD_TOO_LARGE: status.HTTP_413_CONTENT_TOO_LARGE
    if hasattr(status, "HTTP_413_CONTENT_TOO_LARGE")
    else 413,
    BrowserErrorCode.INVALID_URL: _HTTP_422,
    BrowserErrorCode.ELEMENT_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    BrowserErrorCode.ELEMENT_AMBIGUOUS: _HTTP_422,
    BrowserErrorCode.ELEMENT_NOT_VISIBLE: _HTTP_422,
    BrowserErrorCode.ELEMENT_DISABLED: _HTTP_422,
    BrowserErrorCode.BROWSER_OPERATION_CANCELLED: _HTTP_422,
    BrowserErrorCode.NAVIGATION_TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
    BrowserErrorCode.INTERACTION_FAILED: status.HTTP_500_INTERNAL_SERVER_ERROR,
    BrowserErrorCode.SCREENSHOT_FAILED: status.HTTP_500_INTERNAL_SERVER_ERROR,
}


class BrowserAutomationError(AppException):
    """Normalized error raised across Playwright lifecycle, security, and tools."""

    def __init__(
        self,
        code: BrowserErrorCode,
        message: str,
        *,
        details: dict[str, object] | None = None,
    ) -> None:
        safe_message = redact_sensitive_text(message)
        safe_details = sanitize_payload_for_audit(details) if details is not None else None
        super().__init__(
            safe_message,
            error_code=code.value,
            status_code=_BROWSER_HTTP_STATUS.get(code, _HTTP_422),
            details=safe_details if isinstance(safe_details, dict) else None,
        )
        self.browser_error_code = code
