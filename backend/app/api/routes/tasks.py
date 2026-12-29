"""Task persistence API endpoints (execution deferred to Phase 4)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, get_pagination_params
from app.core.constants import TaskStatus
from app.schemas.common import PaginatedResponse, PaginationParams
from app.schemas.task import TaskCreate, TaskDetailResponse, TaskResponse
from app.services import task_service

router = APIRouter()


@router.post(
    "",
    response_model=TaskDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create task",
)
def create_task(
    payload: TaskCreate,
    db: Annotated[Session, Depends(get_db_session)],
) -> TaskDetailResponse:
    """Create a persistent task record with optional ordered steps."""
    task = task_service.create_task(db, payload)
    return TaskDetailResponse.model_validate(task)


@router.get(
    "",
    response_model=PaginatedResponse[TaskResponse],
    summary="List tasks",
)
def list_tasks(
    db: Annotated[Session, Depends(get_db_session)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    task_status: Annotated[TaskStatus | None, Query(alias="status")] = None,
    conversation_id: UUID | None = None,
) -> PaginatedResponse[TaskResponse]:
    """List tasks with pagination and optional status/conversation filtering."""
    items, total = task_service.list_tasks(
        db,
        status=task_status,
        conversation_id=conversation_id,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[TaskResponse](
        items=[TaskResponse.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/{task_id}",
    response_model=TaskDetailResponse,
    summary="Get task details",
)
def get_task(
    task_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
) -> TaskDetailResponse:
    """Retrieve a task and its ordered steps by ID."""
    task = task_service.get_task_with_steps(db, task_id)
    return TaskDetailResponse.model_validate(task)
