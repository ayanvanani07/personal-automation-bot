"""Approval inspection helpers bound to AutomationExecution records."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.automation.engine import AutomationEngine
from app.models.approval import Approval
from app.schemas.approval import ApprovalResponse
from app.services import approval_service


def list_execution_approvals(
    db: Session,
    engine: AutomationEngine,
    execution_id: UUID,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[ApprovalResponse]:
    """List Approval records strictly associated with an execution's linked Task."""
    execution = engine.manager.get_execution(db, execution_id)
    items: list[Approval]
    items, _total = approval_service.list_approvals(
        db,
        task_id=execution.task_id,
        limit=limit,
        offset=offset,
    )
    return [ApprovalResponse.model_validate(item) for item in items]
