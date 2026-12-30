"""Application service bridging execution routes and AutomationEngine."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.automation.engine import AutomationEngine
from app.automation.schemas.execution import (
    AutomationExecutionDetailResponse,
    AutomationExecutionResponse,
    AutomationExecutionStepResponse,
    ExecutionCancelRequest,
    ExecutionCreateRequest,
    ExecutionResumeRequest,
    ExecutionRetryRequest,
)
from app.core.constants import ExecutionStatus
from app.scheduling.schedule_executor import sync_schedule_execution_from_automation
from app.schemas.common import PaginatedResponse


async def create_execution(
    db: Session,
    engine: AutomationEngine,
    payload: ExecutionCreateRequest,
    *,
    request_id: str | None = None,
) -> AutomationExecutionDetailResponse:
    """Create (and optionally run) an execution strictly for an eligible AIPlan."""
    execution = await engine.create_execution(
        db,
        plan_id=payload.plan_id,
        dry_run=payload.dry_run,
        auto_start=payload.auto_start,
        approval_ids=payload.approval_ids,
        request_id=request_id,
    )
    return AutomationExecutionDetailResponse.model_validate(execution)


def list_executions(
    db: Session,
    engine: AutomationEngine,
    *,
    status: ExecutionStatus | None = None,
    conversation_id: UUID | None = None,
    plan_id: UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> PaginatedResponse[AutomationExecutionResponse]:
    """List persisted executions with optional filters."""
    items, total = engine.manager.list_executions(
        db,
        status=status,
        conversation_id=conversation_id,
        plan_id=plan_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[AutomationExecutionResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_execution(
    db: Session,
    engine: AutomationEngine,
    execution_id: UUID,
) -> AutomationExecutionDetailResponse:
    """Retrieve a single execution and its ordered step records."""
    execution = engine.manager.get_execution(db, execution_id)
    return AutomationExecutionDetailResponse.model_validate(execution)


def list_execution_steps(
    db: Session,
    engine: AutomationEngine,
    execution_id: UUID,
) -> list[AutomationExecutionStepResponse]:
    """Retrieve ordered step records belonging to an execution."""
    execution = engine.manager.get_execution(db, execution_id)
    return [AutomationExecutionStepResponse.model_validate(step) for step in execution.steps]


async def resume_execution(
    db: Session,
    engine: AutomationEngine,
    execution_id: UUID,
    payload: ExecutionResumeRequest,
    *,
    request_id: str | None = None,
) -> AutomationExecutionDetailResponse:
    """Start a READY execution or resume one paused at AWAITING_APPROVAL / PAUSED."""
    execution = await engine.resume_execution(
        db,
        execution_id,
        approval_ids=payload.approval_ids,
        request_id=request_id,
    )
    sync_schedule_execution_from_automation(db, execution.id)
    return AutomationExecutionDetailResponse.model_validate(execution)


async def cancel_execution(
    db: Session,
    engine: AutomationEngine,
    execution_id: UUID,
    payload: ExecutionCancelRequest,
) -> AutomationExecutionDetailResponse:
    """Request safe cancellation for an active or waiting execution."""
    execution = await engine.cancel_execution(db, execution_id, reason=payload.reason)
    sync_schedule_execution_from_automation(db, execution.id)
    return AutomationExecutionDetailResponse.model_validate(execution)


async def retry_execution(
    db: Session,
    engine: AutomationEngine,
    execution_id: UUID,
    payload: ExecutionRetryRequest,
    *,
    request_id: str | None = None,
) -> AutomationExecutionDetailResponse:
    """Retry only safe, non-destructive failed steps in an execution."""
    execution = await engine.retry_execution(
        db,
        execution_id,
        step_ids=payload.step_ids,
        request_id=request_id,
    )
    sync_schedule_execution_from_automation(db, execution.id)
    return AutomationExecutionDetailResponse.model_validate(execution)


def delete_execution(
    db: Session,
    engine: AutomationEngine,
    execution_id: UUID,
) -> dict[str, object]:
    """Delete a terminal execution record while leaving audit logs intact."""
    deleted_id = engine.manager.delete_terminal_execution(db, execution_id)
    return {"deleted": True, "execution_id": str(deleted_id)}
