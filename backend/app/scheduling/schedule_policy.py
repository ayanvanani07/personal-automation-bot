"""Schedule lifecycle transition rules, frequency caps, and retry/approval policies."""

from app.core.constants import (
    ALLOWED_SCHEDULE_TRANSITIONS,
    SchedulerErrorCode,
    ScheduleStatus,
)
from app.scheduling.exceptions import SchedulerError


class SchedulePolicyEngine:
    """Enforce allowed schedule status transitions and safety guardrails."""

    def __init__(self, *, max_retry_limit: int = 5) -> None:
        self._max_retry_limit = max(0, int(max_retry_limit))

    def validate_transition(
        self,
        current_status: ScheduleStatus,
        target_status: ScheduleStatus,
    ) -> None:
        if current_status == target_status:
            return
        allowed = ALLOWED_SCHEDULE_TRANSITIONS.get(current_status, frozenset())
        if target_status not in allowed:
            raise SchedulerError(
                SchedulerErrorCode.INVALID_SCHEDULE_TRANSITION,
                f"Cannot transition schedule from '{current_status.value}' to '{target_status.value}'.",
                details={
                    "current_status": current_status.value,
                    "target_status": target_status.value,
                },
            )

    def validate_retry_policy(self, max_retries: int) -> int:
        if max_retries < 0 or max_retries > self._max_retry_limit:
            raise SchedulerError(
                SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                f"max_retries must be between 0 and {self._max_retry_limit}.",
            )
        return max_retries

    @staticmethod
    def calculate_backoff_seconds(base_backoff_seconds: int, retry_number: int) -> int:
        """Compute bounded exponential backoff (base * 2^attempt, capped at 1 hour)."""
        exponent = max(0, min(retry_number - 1, 8))
        return min(3600, max(1, int(base_backoff_seconds)) * (2**exponent))
