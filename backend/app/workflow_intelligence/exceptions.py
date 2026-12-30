"""Domain exceptions for Phase 11 Workflow Intelligence."""

from typing import Any

from fastapi import status

from app.core.constants import WorkflowIntelligenceErrorCode
from app.core.exceptions import AppException

_STATUS_BY_CODE: dict[WorkflowIntelligenceErrorCode, int] = {
    WorkflowIntelligenceErrorCode.PATTERN_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    WorkflowIntelligenceErrorCode.RECOMMENDATION_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    WorkflowIntelligenceErrorCode.WORKFLOW_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    WorkflowIntelligenceErrorCode.INVALID_RECOMMENDATION_STATE: status.HTTP_409_CONFLICT,
    WorkflowIntelligenceErrorCode.EXECUTION_NOT_ELIGIBLE: status.HTTP_422_UNPROCESSABLE_CONTENT,
    WorkflowIntelligenceErrorCode.WORKFLOW_POLICY_DENIED: status.HTTP_403_FORBIDDEN,
    WorkflowIntelligenceErrorCode.WORKFLOW_CONFLICT: status.HTTP_409_CONFLICT,
}


class WorkflowIntelligenceError(AppException):
    """Normalized exception surfaced by Workflow Intelligence services and routes."""

    def __init__(
        self,
        error_code: WorkflowIntelligenceErrorCode,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            error_code=error_code.value,
            status_code=_STATUS_BY_CODE.get(error_code, status.HTTP_400_BAD_REQUEST),
            details=details,
        )
        self.workflow_error_code = error_code
