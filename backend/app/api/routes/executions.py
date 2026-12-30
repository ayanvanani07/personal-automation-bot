"""Plan-based automation execution API routes (no arbitrary tool bypass)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_automation_engine,
    get_db_session,
    get_pagination_params,
)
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
from app.automation.services import (
    execution_log_service,
    execution_service,
)
from app.core.constants import ExecutionStatus, LogLevel
from app.core.logging import request_id_var
from app.schemas.automation import ExecutionLogResponse
from app.schemas.common import PaginatedResponse, PaginationParams

router = APIRouter()


@router.post(
    "",
    response_model=AutomationExecutionDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and optionally start an execution from a validated AI plan",
)
async def create_execution_endpoint(
    payload: ExecutionCreateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
) -> AutomationExecutionDetailResponse:
    """Create a 1:1 AutomationExecution for an eligible validated AIPlan and run ready steps."""
    return await execution_service.create_execution(
        db,
        engine,
        payload,
        request_id=request_id_var.get(),
    )


@router.get(
    "",
    response_model=PaginatedResponse[AutomationExecutionResponse],
    summary="List plan executions",
)
def list_executions_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    status_filter: Annotated[
        ExecutionStatus | None, Query(alias="status")
    ] = None,
    conversation_id: Annotated[UUID | None, Query()] = None,
    plan_id: Annotated[UUID | None, Query()] = None,
) -> PaginatedResponse[AutomationExecutionResponse]:
    """List persisted AutomationExecution records with optional filtering."""
    return execution_service.list_executions(
        db,
        engine,
        status=status_filter,
        conversation_id=conversation_id,
        plan_id=plan_id,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/{execution_id}",
    response_model=AutomationExecutionDetailResponse,
    summary="Get execution status and step details",
)
def get_execution_endpoint(
    execution_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
) -> AutomationExecutionDetailResponse:
    """Retrieve a single AutomationExecution along with all ordered steps."""
    return execution_service.get_execution(db, engine, execution_id)


@router.get(
    "/{execution_id}/steps",
    response_model=list[AutomationExecutionStepResponse],
    summary="List steps belonging to an execution",
)
def list_execution_steps_endpoint(
    execution_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
) -> list[AutomationExecutionStepResponse]:
    """Retrieve ordered step records and sanitized outputs for an execution."""
    return execution_service.list_execution_steps(db, engine, execution_id)


@router.post(
    "/{execution_id}/resume",
    response_model=AutomationExecutionDetailResponse,
    summary="Start a READY execution or resume after approval",
)
async def resume_execution_endpoint(
    execution_id: UUID,
    payload: ExecutionResumeRequest,
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
) -> AutomationExecutionDetailResponse:
    """Resume execution once pending approvals have been decided."""
    return await execution_service.resume_execution(
        db,
        engine,
        execution_id,
        payload,
        request_id=request_id_var.get(),
    )


@router.post(
    "/{execution_id}/cancel",
    response_model=AutomationExecutionDetailResponse,
    summary="Cancel an active or waiting execution",
)
async def cancel_execution_endpoint(
    execution_id: UUID,
    payload: ExecutionCancelRequest,
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
) -> AutomationExecutionDetailResponse:
    """Request safe cancellation without fabricating rollback of completed actions."""
    return await execution_service.cancel_execution(db, engine, execution_id, payload)


@router.get(
    "/{execution_id}/logs",
    response_model=PaginatedResponse[ExecutionLogResponse],
    summary="Retrieve sanitized audit logs for an execution",
)
def list_execution_logs_endpoint(
    execution_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    level: Annotated[LogLevel | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
) -> PaginatedResponse[ExecutionLogResponse]:
    """Return sanitized ExecutionLog records tied to this execution."""
    return execution_log_service.list_execution_logs(
        db,
        engine,
        execution_id,
        level=level,
        event_type=event_type,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "/{execution_id}/retry",
    response_model=AutomationExecutionDetailResponse,
    summary="Retry eligible non-destructive failed steps",
)
async def retry_execution_endpoint(
    execution_id: UUID,
    payload: ExecutionRetryRequest,
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
) -> AutomationExecutionDetailResponse:
    """Re-run eligible non-destructive failed steps while blocking destructive silent repeats."""
    return await execution_service.retry_execution(
        db,
        engine,
        execution_id,
        payload,
        request_id=request_id_var.get(),
    )


@router.delete(
    "/{execution_id}",
    summary="Delete a completed, failed, cancelled, or blocked execution record",
)
def delete_execution_endpoint(
    execution_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
) -> dict[str, object]:
    """Remove a terminal execution record while retaining Task & ExecutionLog history."""
    return execution_service.delete_execution(db, engine, execution_id)
