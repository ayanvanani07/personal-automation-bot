"""Phase 9 scheduling, timezone/DST validation, AI proposal, and execution history API routes."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_db_session,
    get_pagination_params,
    get_schedule_planner,
    get_scheduler_manager,
)
from app.core.constants import ScheduleExecutionStatus, ScheduleStatus, TriggerType
from app.scheduling import NaturalLanguageSchedulePlanner, SchedulerManager
from app.scheduling.schemas import (
    NaturalLanguageScheduleRequest,
    ScheduleAIProposalResponse,
    ScheduleConfirmProposalRequest,
    ScheduleCreateRequest,
    ScheduleExecutionResponse,
    ScheduleListResponse,
    ScheduleNextRunResponse,
    ScheduleResponse,
    ScheduleUpdateRequest,
    ScheduleValidateRequest,
    ScheduleValidateResponse,
)
from app.schemas.common import PaginatedResponse, PaginationParams

router = APIRouter()


@router.post(
    "",
    response_model=ScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an automation schedule bound to a validated AIPlan or Workflow",
)
def create_schedule_endpoint(
    payload: ScheduleCreateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleResponse:
    """Persist a schedule and register it with APScheduler."""
    schedule = manager.service.create_schedule(db, payload)
    manager.register_or_update_job(schedule)
    return manager.service.to_response(db, schedule)


@router.get(
    "",
    response_model=ScheduleListResponse,
    summary="List schedules and scheduler summary counts",
)
def list_schedules_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    status_filter: Annotated[ScheduleStatus | None, Query(alias="status")] = None,
    trigger_type: Annotated[TriggerType | None, Query()] = None,
) -> ScheduleListResponse:
    """List persisted schedules with status/trigger filters and dashboard summary stats."""
    return manager.service.list_schedules(
        db,
        status=status_filter,
        trigger_type=trigger_type,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "/validate",
    response_model=ScheduleValidateResponse,
    summary="Validate schedule trigger, timezone, DST policy, and upcoming runs",
)
def validate_schedule_endpoint(
    payload: ScheduleValidateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleValidateResponse:
    """Validate trigger syntax and compute upcoming UTC/local runs without persisting."""
    return manager.service.validate_schedule_config(db, payload)


@router.post(
    "/propose",
    response_model=ScheduleAIProposalResponse,
    summary="Propose a schedule from natural language (requires confirmation before creation)",
)
async def propose_schedule_endpoint(
    payload: NaturalLanguageScheduleRequest,
    db: Annotated[Session, Depends(get_db_session)],
    planner: Annotated[NaturalLanguageSchedulePlanner, Depends(get_schedule_planner)],
) -> ScheduleAIProposalResponse:
    """Extract schedule draft and validated plan from natural language without creating a schedule."""
    return await planner.propose_schedule(db, payload)


@router.post(
    "/confirm",
    response_model=ScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Explicitly confirm and create a proposed schedule",
)
def confirm_schedule_endpoint(
    payload: ScheduleConfirmProposalRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
    planner: Annotated[NaturalLanguageSchedulePlanner, Depends(get_schedule_planner)],
) -> ScheduleResponse:
    """Create and register a Schedule only after explicit user confirmation."""
    response = planner.confirm_and_create(db, payload, service=manager.service)
    schedule = manager.service.get_schedule(db, response.id)
    manager.register_or_update_job(schedule)
    return response


@router.get(
    "/executions",
    response_model=PaginatedResponse[ScheduleExecutionResponse],
    summary="List scheduled execution history across all schedules",
)
def list_all_schedule_executions_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    schedule_id: Annotated[UUID | None, Query()] = None,
    status_filter: Annotated[ScheduleExecutionStatus | None, Query(alias="status")] = None,
) -> PaginatedResponse[ScheduleExecutionResponse]:
    """Return durable schedule execution records including orphaned history from deleted schedules."""
    items, total = manager.service.list_executions(
        db,
        schedule_id=schedule_id,
        status=status_filter,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse(
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.post(
    "/trigger-due",
    response_model=list[ScheduleExecutionResponse],
    summary="Evaluate due active schedules through misfire handling and AutomationEngine",
)
async def trigger_due_schedules_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
    now_override: Annotated[datetime | None, Query(alias="now")] = None,
) -> list[ScheduleExecutionResponse]:
    """Run due active schedules deterministically with misfire and claim enforcement."""
    rows = await manager.trigger_due_schedules(db, now=now_override)
    return [manager.service.to_execution_response(r) for r in rows]


@router.get(
    "/{schedule_id}",
    response_model=ScheduleResponse,
    summary="Retrieve schedule details",
)
def get_schedule_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleResponse:
    """Get a persisted schedule along with local next-run formatting."""
    schedule = manager.service.get_schedule(db, schedule_id)
    return manager.service.to_response(db, schedule)


@router.put(
    "/{schedule_id}",
    response_model=ScheduleResponse,
    summary="Update schedule configuration, timezone, or execution policy",
)
def update_schedule_endpoint(
    schedule_id: UUID,
    payload: ScheduleUpdateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleResponse:
    """Update a schedule and refresh its registered APScheduler job."""
    schedule = manager.service.update_schedule(db, schedule_id, payload)
    manager.register_or_update_job(schedule)
    return manager.service.to_response(db, schedule)


@router.post(
    "/{schedule_id}/pause",
    response_model=ScheduleResponse,
    summary="Pause an active schedule",
)
def pause_schedule_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleResponse:
    """Pause a schedule and remove its pending APScheduler job."""
    schedule = manager.service.pause_schedule(db, schedule_id)
    manager.pause_job(schedule.id)
    return manager.service.to_response(db, schedule)


@router.post(
    "/{schedule_id}/resume",
    response_model=ScheduleResponse,
    summary="Resume a paused schedule",
)
def resume_schedule_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleResponse:
    """Resume a paused schedule and re-register it with APScheduler."""
    schedule = manager.service.resume_schedule(db, schedule_id)
    manager.resume_job(schedule)
    return manager.service.to_response(db, schedule)


@router.post(
    "/{schedule_id}/enable",
    response_model=ScheduleResponse,
    summary="Enable a disabled or paused schedule",
)
def enable_schedule_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleResponse:
    """Enable a schedule and register its next occurrence."""
    schedule = manager.service.enable_schedule(db, schedule_id)
    manager.register_or_update_job(schedule)
    return manager.service.to_response(db, schedule)


@router.post(
    "/{schedule_id}/disable",
    response_model=ScheduleResponse,
    summary="Disable an active or paused schedule",
)
def disable_schedule_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleResponse:
    """Disable a schedule without deleting it or its history."""
    schedule = manager.service.disable_schedule(db, schedule_id)
    manager.remove_job(schedule.id)
    return manager.service.to_response(db, schedule)


@router.post(
    "/{schedule_id}/cancel",
    response_model=ScheduleResponse,
    summary="Cancel a schedule",
)
def cancel_schedule_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleResponse:
    """Cancel a schedule cleanly while keeping execution history intact."""
    schedule = manager.service.cancel_schedule(db, schedule_id)
    manager.remove_job(schedule.id)
    return manager.service.to_response(db, schedule)


@router.post(
    "/{schedule_id}/trigger",
    response_model=ScheduleExecutionResponse,
    summary="Trigger an immediate run of an active schedule through AutomationEngine",
)
async def run_schedule_now_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> ScheduleExecutionResponse:
    """Execute one immediate occurrence of an active schedule via AutomationEngine."""
    schedule = manager.service.get_schedule(db, schedule_id)
    exec_row = await manager.run_schedule_now(db, schedule.id)
    if exec_row is None:
        from app.core.constants import SchedulerErrorCode
        from app.scheduling.exceptions import SchedulerError

        raise SchedulerError(
            SchedulerErrorCode.INVALID_SCHEDULE_TRANSITION,
            f"Schedule '{schedule.name}' must be ACTIVE and enabled to run immediately.",
        )
    return manager.service.to_execution_response(exec_row)


@router.delete(
    "/{schedule_id}",
    summary="Delete a schedule while preserving execution history",
)
def delete_schedule_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
) -> dict[str, Any]:
    """Delete a schedule definition without deleting ScheduleExecution or AutomationExecution history."""
    manager.remove_job(schedule_id)
    return manager.service.delete_schedule(db, schedule_id)


@router.get(
    "/{schedule_id}/executions",
    response_model=PaginatedResponse[ScheduleExecutionResponse],
    summary="List execution history for a single schedule",
)
def list_schedule_executions_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    status_filter: Annotated[ScheduleExecutionStatus | None, Query(alias="status")] = None,
) -> PaginatedResponse[ScheduleExecutionResponse]:
    """List paginated execution attempts and outcomes for one schedule."""
    items, total = manager.service.list_executions(
        db,
        schedule_id=schedule_id,
        status=status_filter,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse(
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/{schedule_id}/next-run",
    response_model=ScheduleNextRunResponse,
    summary="Compute next and upcoming scheduled run times in UTC and local timezone",
)
def get_schedule_next_run_endpoint(
    schedule_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    manager: Annotated[SchedulerManager, Depends(get_scheduler_manager)],
    count: Annotated[int, Query(ge=1, le=20)] = 5,
) -> ScheduleNextRunResponse:
    """Return UTC and local-timezone upcoming run timestamps for a schedule."""
    return manager.service.get_next_run(db, schedule_id, count=count)
