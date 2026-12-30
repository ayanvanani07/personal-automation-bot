"""Execution audit log lookup service backed by Phase 3 AuditManager."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.automation.engine import AutomationEngine
from app.core.constants import LogLevel
from app.schemas.automation import ExecutionLogResponse
from app.schemas.common import PaginatedResponse
from app.security.audit_manager import AuditManager

_audit_manager = AuditManager()


def list_execution_logs(
    db: Session,
    engine: AutomationEngine,
    execution_id: UUID,
    *,
    level: LogLevel | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> PaginatedResponse[ExecutionLogResponse]:
    """Retrieve sanitized ExecutionLog rows linked to an execution's Task."""
    execution = engine.manager.get_execution(db, execution_id)
    items, total = _audit_manager.list_logs(
        db,
        task_id=execution.task_id,
        level=level,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(
        items=[ExecutionLogResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
