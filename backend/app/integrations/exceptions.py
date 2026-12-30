"""Normalized Phase 10 integration exception hierarchy with secret-safe messages."""

from fastapi import status

from app.core.constants import IntegrationErrorCode
from app.core.exceptions import AppException
from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)

_INTEGRATION_HTTP_STATUS: dict[IntegrationErrorCode, int] = {
    IntegrationErrorCode.INTEGRATION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    IntegrationErrorCode.PROVIDER_NOT_SUPPORTED: status.HTTP_404_NOT_FOUND,
    IntegrationErrorCode.CONNECTION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    IntegrationErrorCode.RESOURCE_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    IntegrationErrorCode.ACCOUNT_OWNERSHIP_MISMATCH: status.HTTP_403_FORBIDDEN,
    IntegrationErrorCode.INSUFFICIENT_SCOPES: status.HTTP_403_FORBIDDEN,
    IntegrationErrorCode.PERMISSION_DENIED: status.HTTP_403_FORBIDDEN,
    IntegrationErrorCode.OAUTH_NOT_CONFIGURED: status.HTTP_503_SERVICE_UNAVAILABLE,
    IntegrationErrorCode.INVALID_OAUTH_STATE: _HTTP_422,
    IntegrationErrorCode.OAUTH_STATE_REPLAYED: status.HTTP_409_CONFLICT,
    IntegrationErrorCode.OAUTH_ORIGIN_MISMATCH: status.HTTP_403_FORBIDDEN,
    IntegrationErrorCode.OAUTH_EXCHANGE_FAILED: status.HTTP_502_BAD_GATEWAY,
    IntegrationErrorCode.TOKEN_EXPIRED: status.HTTP_401_UNAUTHORIZED,
    IntegrationErrorCode.TOKEN_REVOKED: status.HTTP_401_UNAUTHORIZED,
    IntegrationErrorCode.RATE_LIMIT_EXCEEDED: status.HTTP_429_TOO_MANY_REQUESTS,
    IntegrationErrorCode.QUOTA_EXCEEDED: status.HTTP_429_TOO_MANY_REQUESTS,
    IntegrationErrorCode.PROVIDER_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
    IntegrationErrorCode.NETWORK_TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
    IntegrationErrorCode.INVALID_REQUEST: _HTTP_422,
    IntegrationErrorCode.DUPLICATE_OPERATION_PREVENTED: status.HTTP_409_CONFLICT,
}


class IntegrationError(AppException):
    """Normalized exception raised by OAuth, token lifecycle, and external API adapters."""

    def __init__(
        self,
        code: IntegrationErrorCode,
        message: str,
        *,
        provider: str | None = None,
        retry_after_seconds: int | None = None,
        details: dict[str, object] | None = None,
    ) -> None:
        safe_message = redact_sensitive_text(message)
        safe_details = sanitize_payload_for_audit(details) if details is not None else {}
        merged_details: dict[str, object] = (
            dict(safe_details) if isinstance(safe_details, dict) else {}
        )
        if provider:
            merged_details.setdefault("provider", provider)
        if retry_after_seconds is not None:
            merged_details.setdefault("retry_after_seconds", retry_after_seconds)
        super().__init__(
            safe_message,
            error_code=code.value,
            status_code=_INTEGRATION_HTTP_STATUS.get(code, _HTTP_422),
            details=merged_details or None,
        )
        self.integration_error_code = code
        self.provider = provider
        self.retry_after_seconds = retry_after_seconds
