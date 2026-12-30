"""Normalized AI orchestration exceptions mapped cleanly to HTTP error responses."""

from fastapi import status

from app.ai.exceptions import AIProviderError, sanitize_ai_error_text
from app.core.constants import AIErrorCode, OrchestrationErrorCode
from app.core.exceptions import AppException

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)

_ORCHESTRATION_HTTP_STATUS: dict[OrchestrationErrorCode, int] = {
    OrchestrationErrorCode.INVALID_USER_REQUEST: _HTTP_422,
    OrchestrationErrorCode.INTENT_CLASSIFICATION_FAILED: _HTTP_422,
    OrchestrationErrorCode.CLARIFICATION_REQUIRED: _HTTP_422,
    OrchestrationErrorCode.CONTEXT_BUILD_FAILED: _HTTP_422,
    OrchestrationErrorCode.PLAN_GENERATION_FAILED: _HTTP_422,
    OrchestrationErrorCode.PLAN_VALIDATION_FAILED: _HTTP_422,
    OrchestrationErrorCode.UNKNOWN_TOOL: _HTTP_422,
    OrchestrationErrorCode.TOOL_DISABLED: status.HTTP_403_FORBIDDEN,
    OrchestrationErrorCode.INVALID_TOOL_PARAMETERS: _HTTP_422,
    OrchestrationErrorCode.INVALID_PLAN_DEPENDENCY: _HTTP_422,
    OrchestrationErrorCode.PLAN_TOO_LARGE: _HTTP_422,
    OrchestrationErrorCode.PROVIDER_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
    OrchestrationErrorCode.PROVIDER_QUOTA_EXHAUSTED: status.HTTP_429_TOO_MANY_REQUESTS,
    OrchestrationErrorCode.REQUEST_TIMEOUT: status.HTTP_504_GATEWAY_TIMEOUT,
    OrchestrationErrorCode.UNSUPPORTED_INTENT: _HTTP_422,
}


class AIOrchestrationError(AppException):
    """Normalized exception raised across intent, planning, and validation layers."""

    def __init__(
        self,
        code: OrchestrationErrorCode,
        message: str,
        *,
        details: dict[str, object] | None = None,
    ) -> None:
        safe_message = sanitize_ai_error_text(message)
        super().__init__(
            safe_message,
            error_code=code.value,
            status_code=_ORCHESTRATION_HTTP_STATUS.get(code, _HTTP_422),
            details=details,
        )
        self.orchestration_error_code = code


def map_provider_error(exc: AIProviderError) -> AIOrchestrationError:
    """Translate Phase 4 AIProviderError into a normalized OrchestrationErrorCode."""
    if exc.ai_error_code in {AIErrorCode.FREE_QUOTA_EXHAUSTED, AIErrorCode.RATE_LIMIT_EXCEEDED}:
        mapped = OrchestrationErrorCode.PROVIDER_QUOTA_EXHAUSTED
    elif exc.ai_error_code == AIErrorCode.REQUEST_TIMEOUT:
        mapped = OrchestrationErrorCode.REQUEST_TIMEOUT
    else:
        mapped = OrchestrationErrorCode.PROVIDER_UNAVAILABLE

    details: dict[str, object] = {"provider_error_code": exc.ai_error_code.value}
    if exc.provider_id:
        details["provider_id"] = exc.provider_id
    if exc.model_id:
        details["model_id"] = exc.model_id

    return AIOrchestrationError(mapped, exc.message, details=details)
