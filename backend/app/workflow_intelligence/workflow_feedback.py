"""User feedback persistence tied strictly to AutomationExecutions and WorkflowPatterns."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.constants import WorkflowIntelligenceErrorCode
from app.core.security import strip_prompt_delimiter_tags
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.automation_execution import AutomationExecution
from app.models.workflow_intelligence import WorkflowFeedback, WorkflowPattern
from app.workflow_intelligence.exceptions import WorkflowIntelligenceError
from app.workflow_intelligence.pattern_utils import compute_execution_signature_safe
from app.workflow_intelligence.schemas import WorkflowFeedbackCreateRequest


class WorkflowFeedbackService:
    """Record user feedback without allowing feedback to alter security policies or risk tiers."""

    def __init__(self, *, event_manager: EventManager | None = None) -> None:
        self._events = event_manager

    def submit_feedback(
        self,
        db: Session,
        payload: WorkflowFeedbackCreateRequest,
    ) -> WorkflowFeedback:
        execution = db.scalar(
            select(AutomationExecution)
            .options(selectinload(AutomationExecution.steps))
            .where(AutomationExecution.id == payload.execution_id)
        )
        if execution is None:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.EXECUTION_NOT_ELIGIBLE,
                f"Execution '{payload.execution_id}' was not found.",
            )

        pattern_id = payload.workflow_pattern_id
        workflow_id = payload.workflow_id

        if pattern_id is None:
            sig = compute_execution_signature_safe(execution)
            if sig is not None:
                pattern = db.scalar(
                    select(WorkflowPattern).where(WorkflowPattern.pattern_signature == sig)
                )
                if pattern is not None:
                    pattern_id = pattern.id
                    workflow_id = workflow_id or pattern.workflow_id

        safe_text = (
            strip_prompt_delimiter_tags(payload.feedback_text)[:2000]
            if payload.feedback_text
            else None
        )
        row = WorkflowFeedback(
            execution_id=execution.id,
            workflow_pattern_id=pattern_id,
            workflow_id=workflow_id,
            user_rating=payload.user_rating.value,
            feedback_text=safe_text,
        )
        db.add(row)
        db.commit()
        db.refresh(row)

        if self._events is not None:
            self._events.publish_sync(
                EventType.WORKFLOW_FEEDBACK_RECEIVED,
                {
                    "feedback_id": str(row.id),
                    "execution_id": str(row.execution_id),
                    "user_rating": row.user_rating,
                    "workflow_pattern_id": str(row.workflow_pattern_id)
                    if row.workflow_pattern_id
                    else None,
                },
            )
        return row

    def list_feedback(
        self,
        db: Session,
        *,
        execution_id: UUID | None = None,
        pattern_id: UUID | None = None,
        limit: int = 50,
    ) -> list[WorkflowFeedback]:
        stmt = select(WorkflowFeedback).order_by(WorkflowFeedback.created_at.desc())
        if execution_id is not None:
            stmt = stmt.where(WorkflowFeedback.execution_id == execution_id)
        if pattern_id is not None:
            stmt = stmt.where(WorkflowFeedback.workflow_pattern_id == pattern_id)
        return list(db.scalars(stmt.limit(limit)).all())
