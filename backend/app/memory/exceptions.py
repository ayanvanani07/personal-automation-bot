"""Domain exceptions for the Phase 11 Memory subsystem."""

from typing import Any

from fastapi import status

from app.core.constants import MemoryErrorCode
from app.core.exceptions import AppException

_STATUS_BY_CODE: dict[MemoryErrorCode, int] = {
    MemoryErrorCode.MEMORY_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    MemoryErrorCode.MEMORY_DISABLED: status.HTTP_403_FORBIDDEN,
    MemoryErrorCode.MEMORY_POLICY_DENIED: status.HTTP_403_FORBIDDEN,
    MemoryErrorCode.SENSITIVE_CONTENT_BLOCKED: status.HTTP_422_UNPROCESSABLE_CONTENT,
    MemoryErrorCode.DUPLICATE_MEMORY: status.HTTP_409_CONFLICT,
    MemoryErrorCode.INVALID_MEMORY_CATEGORY: status.HTTP_422_UNPROCESSABLE_CONTENT,
    MemoryErrorCode.MEMORY_APPROVAL_REQUIRED: status.HTTP_403_FORBIDDEN,
    MemoryErrorCode.MEMORY_EXPIRED: status.HTTP_410_GONE,
}


class MemoryError(AppException):
    """Normalized exception surfaced by MemoryManager and /api/v1/memory routes."""

    def __init__(
        self,
        error_code: MemoryErrorCode,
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
        self.memory_error_code = error_code
