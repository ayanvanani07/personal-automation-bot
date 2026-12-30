"""Persistent approval request creation, decision transitions, and single-use consumption."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.constants import ApprovalStatus
from app.core.exceptions import (
    InvalidStateTransitionError,
    NotFoundError,
    PermissionDeniedError,
)
from app.core.security import sanitize_payload_for_audit
from app.models.approval import Approval
from app.models.task import Task
from app.models.task_step import TaskStep
from app.utils.datetime_utils import utc_now


class ApprovalManager:
    """Manage Approval records and enforce exact single-use snapshot consumption."""

    def create_request(
        self,
        db: Session,
        *,
        task_id: UUID,
        task_step_id: UUID | None = None,
        action_type: str,
        target: str,
        parameters_snapshot: dict[str, Any],
        expires_at: datetime | None = None,
    ) -> Approval:
        task = db.get(Task, task_id)
        if task is None:
            raise NotFoundError("Task", task_id)

        if task_step_id is not None:
            step = db.get(TaskStep, task_step_id)
            if step is None or step.task_id != task_id:
                raise NotFoundError("TaskStep", task_step_id)

        approval = Approval(
            task_id=task_id,
            task_step_id=task_step_id,
            action_type=action_type.strip(),
            target=target.strip(),
            parameters_snapshot=sanitize_payload_for_audit(parameters_snapshot),
            status=ApprovalStatus.PENDING.value,
            requested_at=utc_now(),
            expires_at=expires_at,
        )
        db.add(approval)
        db.commit()
        db.refresh(approval)
        return approval

    def get(self, db: Session, approval_id: UUID) -> Approval:
        approval = db.get(Approval, approval_id)
        if approval is None:
            raise NotFoundError("Approval", approval_id)
        return approval

    def list(
        self,
        db: Session,
        *,
        status: ApprovalStatus | None = None,
        task_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Approval], int]:
        count_stmt = select(func.count()).select_from(Approval)
        items_stmt = select(Approval)

        if status is not None:
            count_stmt = count_stmt.where(Approval.status == status.value)
            items_stmt = items_stmt.where(Approval.status == status.value)
        if task_id is not None:
            count_stmt = count_stmt.where(Approval.task_id == task_id)
            items_stmt = items_stmt.where(Approval.task_id == task_id)

        total = db.scalar(count_stmt) or 0
        items = list(
            db.scalars(
                items_stmt.order_by(Approval.requested_at.desc(), Approval.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, int(total)

    def approve(self, db: Session, approval_id: UUID) -> Approval:
        approval = self.get(db, approval_id)
        if approval.expires_at is not None and approval.expires_at <= utc_now():
            if approval.status in {ApprovalStatus.PENDING.value, ApprovalStatus.APPROVED.value}:
                approval.status = ApprovalStatus.EXPIRED.value
                db.commit()
            raise PermissionDeniedError(
                f"Approval '{approval_id}' has expired and can no longer be approved.",
                details={"approval_id": str(approval_id)},
            )
        if approval.status != ApprovalStatus.PENDING.value:
            raise InvalidStateTransitionError(approval.status, ApprovalStatus.APPROVED.value)

        approval.status = ApprovalStatus.APPROVED.value
        approval.decided_at = utc_now()
        db.commit()
        db.refresh(approval)
        return approval

    def reject(
        self,
        db: Session,
        approval_id: UUID,
        *,
        reason: str | None = None,
    ) -> Approval:
        approval = self.get(db, approval_id)
        if approval.status != ApprovalStatus.PENDING.value:
            raise InvalidStateTransitionError(approval.status, ApprovalStatus.REJECTED.value)

        approval.status = ApprovalStatus.REJECTED.value
        approval.decided_at = utc_now()
        approval.rejection_reason = reason.strip() if reason and reason.strip() else None
        db.commit()
        db.refresh(approval)
        return approval

    def verify_approved_for_execution(
        self,
        db: Session,
        approval_id: UUID,
        *,
        action_type: str,
        target: str,
        parameters_snapshot: dict[str, Any],
    ) -> Approval:
        approval = self.get(db, approval_id)
        if approval.expires_at is not None and approval.expires_at <= utc_now():
            if approval.status in {ApprovalStatus.PENDING.value, ApprovalStatus.APPROVED.value}:
                approval.status = ApprovalStatus.EXPIRED.value
                db.commit()
            raise PermissionDeniedError(
                f"Approval '{approval_id}' has expired and cannot authorize execution.",
                details={"approval_id": str(approval_id)},
            )
        if approval.status != ApprovalStatus.APPROVED.value:
            raise PermissionDeniedError(
                f"Approval '{approval_id}' has status '{approval.status}', not 'approved'.",
                details={"approval_id": str(approval_id), "status": approval.status},
            )
        if approval.consumed_at is not None:
            raise PermissionDeniedError(
                f"Approval '{approval_id}' has already been consumed.",
                details={"approval_id": str(approval_id)},
            )

        expected_snapshot = sanitize_payload_for_audit(parameters_snapshot)
        if (
            approval.action_type != action_type
            or approval.target != target
            or approval.parameters_snapshot != expected_snapshot
        ):
            raise PermissionDeniedError(
                "Approval snapshot does not match the requested tool operation.",
                details={"approval_id": str(approval_id)},
            )
        return approval

    def consume_approved_for_execution(
        self,
        db: Session,
        approval_id: UUID,
        *,
        action_type: str,
        target: str,
        parameters_snapshot: dict[str, Any],
    ) -> Approval:
        """Verify snapshot match and atomically mark an approval as consumed once."""
        self.verify_approved_for_execution(
            db,
            approval_id,
            action_type=action_type,
            target=target,
            parameters_snapshot=parameters_snapshot,
        )
        now = utc_now()
        stmt = (
            update(Approval)
            .where(
                Approval.id == approval_id,
                Approval.status == ApprovalStatus.APPROVED.value,
                Approval.consumed_at.is_(None),
            )
            .values(consumed_at=now)
        )
        result = db.execute(stmt)
        if result.rowcount != 1:
            db.rollback()
            raise PermissionDeniedError(
                f"Approval '{approval_id}' could not be consumed atomically.",
                details={"approval_id": str(approval_id)},
            )
        db.commit()
        return self.get(db, approval_id)
