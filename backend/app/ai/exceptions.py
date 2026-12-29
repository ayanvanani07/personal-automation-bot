"""Normalized AI provider exception hierarchy and secret redaction utilities."""

from fastapi import status

from app.core.constants import AIErrorCode
from app.core.exceptions import AppException
from app.core.logging import redact_sensitive_text

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)

_ERROR_HTTP_STATUS: dict[AIErrorCode, int] = {
    AIErrorCode.PROVIDER_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    AIErrorCode.MODEL_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    AIErrorCode.PROVIDER_DISABLED: status.HTTP_403_FORBIDDEN,
    AIErrorCode.PAID_PROVIDER_BLOCKED: status.HTTP_403_FORBIDDEN,
    AIErrorCode.AUTHENTICATION_FAILED: status.HTTP_401_UNAUTHORIZED,
    AIErrorCode.PROVIDER_NOT_CONFIGURED: _HTTP_422,
    AIErrorCode.MODEL_NOT_AVAILABLE: _HTTP_422,
    AIErrorCode.UNSUPPORTED_CAPABILITY: _HTTP_422,
    AIErrorCode.RATE_LIMIT_EXCEEDED: status.HTTP_429_TOO_MANY_REQUESTS,
    AIErrorCode.FREE_QUOTA_EXHAUSTED: status.HTTP_429_TOO_MANY_REQUESTS,
    AIErrorCode.PROVIDER_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
    AIErrorCode.CONNECTION_FAILED: status.HTTP_503_SERVICE_UNAVAILABLE,
    AIErrorCode.REQUEST_TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
    AIErrorCode.INVALID_RESPONSE: status.HTTP_502_BAD_GATEWAY,
}


def sanitize_ai_error_text(
    text: str,
    *,
    secrets_to_scrub: tuple[str, ...] = (),
) -> str:
    """Scrub secret values and API key patterns from error messages safely."""
    sanitized = redact_sensitive_text(text)
    for secret in secrets_to_scrub:
        stripped = secret.strip()
        if stripped and len(stripped) >= 6:
            sanitized = sanitized.replace(stripped, "[REDACTED]")
    return sanitized


class AIProviderError(AppException):
    """Normalized exception raised across all local and cloud AI providers."""

    def __init__(
        self,
        code: AIErrorCode,
        message: str,
        *,
        provider_id: str | None = None,
        model_id: str | None = None,
        details: dict[str, object] | None = None,
        secrets_to_scrub: tuple[str, ...] = (),
    ) -> None:
        safe_message = sanitize_ai_error_text(message, secrets_to_scrub=secrets_to_scrub)
        merged_details: dict[str, object] = {}
        if provider_id is not None:
            merged_details["provider_id"] = provider_id
        if model_id is not None:
            merged_details["model_id"] = model_id
        if details:
            merged_details.update(details)

        super().__init__(
            safe_message,
            error_code=code.value,
            status_code=_ERROR_HTTP_STATUS.get(code, status.HTTP_502_BAD_GATEWAY),
            details=merged_details or None,
        )
        self.ai_error_code = code
        self.provider_id = provider_id
        self.model_id = model_id
