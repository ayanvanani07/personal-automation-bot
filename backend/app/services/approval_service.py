"""Service layer orchestrating approvals, audit logs, and real-time events."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.constants import ApprovalStatus, LogLevel
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.approval import Approval
from app.schemas.approval import ApprovalCreate
from app.security.approval_manager import ApprovalManager
from app.security.audit_manager import AuditManager

_approval_manager = ApprovalManager()
_audit_manager = AuditManager()


def create_approval_request(
    db: Session,
    payload: ApprovalCreate,
    *,
    event_manager: EventManager | None = None,
) -> Approval:
    """Create a pending approval request, audit it, and emit a real-time event."""
    approval = _approval_manager.create_request(
        db,
        task_id=payload.task_id,
        task_step_id=payload.task_step_id,
        action_type=payload.action_type,
        target=payload.target,
        parameters_snapshot=payload.parameters_snapshot,
    )
    _audit_manager.record(
        db,
        task_id=approval.task_id,
        task_step_id=approval.task_step_id,
        level=LogLevel.INFO,
        event_type="approval.requested",
        message=f"Approval requested for '{approval.action_type}' on '{approval.target}'.",
        metadata={"approval_id": str(approval.id), "action_type": approval.action_type},
    )
    if event_manager is not None:
        event_manager.publish_sync(
            EventType.APPROVAL_REQUESTED,
            {
                "approval_id": str(approval.id),
                "task_id": str(approval.task_id),
                "action_type": approval.action_type,
                "target": approval.target,
                "status": approval.status,
            },
        )
    return approval


def get_approval(db: Session, approval_id: UUID) -> Approval:
    return _approval_manager.get(db, approval_id)


def list_approvals(
    db: Session,
    *,
    status: ApprovalStatus | None = None,
    task_id: UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Approval], int]:
    return _approval_manager.list(
        db,
        status=status,
        task_id=task_id,
        limit=limit,
        offset=offset,
    )


def approve_request(
    db: Session,
    approval_id: UUID,
    *,
    event_manager: EventManager | None = None,
) -> Approval:
    """Approve a pending request, record audit log, and notify WebSocket clients."""
    approval = _approval_manager.approve(db, approval_id)
    _audit_manager.record(
        db,
        task_id=approval.task_id,
        task_step_id=approval.task_step_id,
        level=LogLevel.INFO,
        event_type="approval.approved",
        message=f"Approved '{approval.action_type}' on '{approval.target}'.",
        metadata={"approval_id": str(approval.id), "action_type": approval.action_type},
    )
    if event_manager is not None:
        event_manager.publish_sync(
            EventType.APPROVAL_DECIDED,
            {
                "approval_id": str(approval.id),
                "task_id": str(approval.task_id),
                "action_type": approval.action_type,
                "status": approval.status,
            },
        )
    return approval


def reject_request(
    db: Session,
    approval_id: UUID,
    *,
    reason: str | None = None,
    event_manager: EventManager | None = None,
) -> Approval:
    """Reject a pending request, record audit log, and notify WebSocket clients."""
    approval = _approval_manager.reject(db, approval_id, reason=reason)
    _audit_manager.record(
        db,
        task_id=approval.task_id,
        task_step_id=approval.task_step_id,
        level=LogLevel.WARNING,
        event_type="approval.rejected",
        message=f"Rejected '{approval.action_type}' on '{approval.target}'.",
        metadata={
            "approval_id": str(approval.id),
            "action_type": approval.action_type,
            "reason": approval.rejection_reason,
        },
    )
    if event_manager is not None:
        event_manager.publish_sync(
            EventType.APPROVAL_DECIDED,
            {
                "approval_id": str(approval.id),
                "task_id": str(approval.task_id),
                "action_type": approval.action_type,
                "status": approval.status,
            },
        )
    return approval
