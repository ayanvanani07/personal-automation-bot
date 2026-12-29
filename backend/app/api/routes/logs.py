"""Read-only execution and security audit log retrieval endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, get_pagination_params
from app.core.constants import LogLevel
from app.schemas.automation import ExecutionLogResponse
from app.schemas.common import PaginatedResponse, PaginationParams
from app.security.audit_manager import AuditManager

router = APIRouter()
_audit_manager = AuditManager()


@router.get("", response_model=PaginatedResponse[ExecutionLogResponse], summary="List audit logs")
def list_logs(
    db: Annotated[Session, Depends(get_db_session)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    level: LogLevel | None = None,
    task_id: UUID | None = None,
    event_type: Annotated[str | None, Query(max_length=100)] = None,
) -> PaginatedResponse[ExecutionLogResponse]:
    """List persisted execution and security audit log records."""
    items, total = _audit_manager.list_logs(
        db,
        level=level,
        task_id=task_id,
        event_type=event_type,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse[ExecutionLogResponse](
        items=[ExecutionLogResponse.model_validate(item) for item in items],
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )
