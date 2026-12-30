"""Explicit state machine transitions for AutomationExecution and AutomationExecutionStep."""

from datetime import datetime

from app.automation.exceptions import ExecutionError
from app.core.constants import (
    ALLOWED_EXECUTION_STEP_TRANSITIONS,
    ALLOWED_EXECUTION_TRANSITIONS,
    ExecutionErrorCode,
    ExecutionStatus,
    ExecutionStepStatus,
)
from app.models.automation_execution import (
    AutomationExecution,
    AutomationExecutionStep,
)
from app.utils.datetime_utils import utc_now


def transition_execution_status(
    execution: AutomationExecution,
    target_status: ExecutionStatus,
    *,
    now: datetime | None = None,
) -> None:
    """Validate and apply an execution status transition with lifecycle timestamps."""
    current = ExecutionStatus(execution.status)
    if current == target_status:
        return

    allowed = ALLOWED_EXECUTION_TRANSITIONS.get(current, frozenset())
    if target_status not in allowed:
        raise ExecutionError(
            ExecutionErrorCode.INVALID_EXECUTION_STATE,
            f"Invalid execution transition from '{current.value}' to '{target_status.value}'.",
            details={
                "execution_id": str(execution.id),
                "current_status": current.value,
                "target_status": target_status.value,
            },
        )

    timestamp = now or utc_now()
    execution.status = target_status.value
    execution.updated_at = timestamp
    if target_status == ExecutionStatus.RUNNING and execution.started_at is None:
        execution.started_at = timestamp
    elif target_status == ExecutionStatus.CANCELLED:
        if execution.cancelled_at is None:
            execution.cancelled_at = timestamp
        if execution.completed_at is None:
            execution.completed_at = timestamp
    elif target_status in {
        ExecutionStatus.COMPLETED,
        ExecutionStatus.PARTIALLY_COMPLETED,
        ExecutionStatus.FAILED,
        ExecutionStatus.BLOCKED,
    } and execution.completed_at is None:
        execution.completed_at = timestamp


def transition_step_status(
    step: AutomationExecutionStep,
    target_status: ExecutionStepStatus,
    *,
    now: datetime | None = None,
) -> None:
    """Validate and apply an execution step status transition with timing timestamps."""
    current = ExecutionStepStatus(step.status)
    if current == target_status:
        return

    allowed = ALLOWED_EXECUTION_STEP_TRANSITIONS.get(current, frozenset())
    if target_status not in allowed:
        raise ExecutionError(
            ExecutionErrorCode.INVALID_EXECUTION_STATE,
            f"Invalid step '{step.step_id}' transition from '{current.value}' to '{target_status.value}'.",
            details={
                "step_id": step.step_id,
                "current_status": current.value,
                "target_status": target_status.value,
            },
        )

    timestamp = now or utc_now()
    step.status = target_status.value
    step.updated_at = timestamp
    if target_status == ExecutionStepStatus.RUNNING and step.started_at is None:
        step.started_at = timestamp
    elif target_status in {
        ExecutionStepStatus.SUCCEEDED,
        ExecutionStepStatus.FAILED,
        ExecutionStepStatus.SKIPPED,
        ExecutionStepStatus.BLOCKED,
        ExecutionStepStatus.CANCELLED,
    } and step.completed_at is None:
        step.completed_at = timestamp
