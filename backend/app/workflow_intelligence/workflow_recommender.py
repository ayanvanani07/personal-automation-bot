"""Grounded recommendation generator, deduplicator, and user-confirmation handler."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import (
    WorkflowIntelligenceErrorCode,
    WorkflowRecommendationStatus,
)
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.workflow_intelligence import (
    WorkflowFeedback,
    WorkflowPattern,
    WorkflowRecommendation,
)
from app.utils.datetime_utils import utc_now
from app.workflow_intelligence.exceptions import WorkflowIntelligenceError
from app.workflow_intelligence.schemas import (
    RecommendationAcceptRequest,
    RecommendationDismissRequest,
    ReusableWorkflowSaveRequest,
)
from app.workflow_intelligence.workflow_optimizer import WorkflowOptimizer
from app.workflow_intelligence.workflow_templates import WorkflowTemplateService


class WorkflowRecommender:
    """Create non-duplicate workflow recommendations and require explicit user confirmation."""

    def __init__(
        self,
        *,
        optimizer: WorkflowOptimizer | None = None,
        event_manager: EventManager | None = None,
    ) -> None:
        self._optimizer = optimizer or WorkflowOptimizer()
        self._events = event_manager

    def sync_recommendations(
        self,
        db: Session,
        patterns: list[WorkflowPattern],
    ) -> list[WorkflowRecommendation]:
        created_or_updated: list[WorkflowRecommendation] = []
        now = utc_now()

        for pattern in patterns:
            fb_entries = list(
                db.scalars(
                    select(WorkflowFeedback).where(WorkflowFeedback.workflow_pattern_id == pattern.id)
                ).all()
            )
            proposals = self._optimizer.evaluate_pattern(pattern, feedback_entries=fb_entries)
            for proposal in proposals:
                existing = db.scalar(
                    select(WorkflowRecommendation).where(
                        WorkflowRecommendation.recommendation_key == proposal.recommendation_key
                    )
                )
                if existing is not None:
                    # Respect prior user accept or dismiss decisions — never resurrect dismissed items
                    if existing.status == WorkflowRecommendationStatus.PENDING.value:
                        existing.title = proposal.title
                        existing.reason = proposal.reason
                        existing.estimated_benefit = proposal.estimated_benefit
                        existing.suggested_definition = proposal.suggested_definition
                        existing.updated_at = now
                        created_or_updated.append(existing)
                    continue

                rec = WorkflowRecommendation(
                    workflow_pattern_id=proposal.pattern_id,
                    recommendation_type=proposal.recommendation_type.value,
                    recommendation_key=proposal.recommendation_key,
                    title=proposal.title,
                    reason=proposal.reason,
                    estimated_benefit=proposal.estimated_benefit,
                    suggested_definition=proposal.suggested_definition,
                    status=WorkflowRecommendationStatus.PENDING.value,
                )
                db.add(rec)
                db.flush()
                created_or_updated.append(rec)
                if self._events is not None:
                    self._events.publish_sync(
                        EventType.WORKFLOW_RECOMMENDATION_CREATED,
                        {
                            "recommendation_id": str(rec.id),
                            "recommendation_type": rec.recommendation_type,
                            "pattern_id": str(pattern.id),
                            "title": rec.title,
                        },
                    )

        db.commit()
        return created_or_updated

    def list_recommendations(
        self,
        db: Session,
        *,
        status: WorkflowRecommendationStatus | None = None,
    ) -> list[WorkflowRecommendation]:
        stmt = select(WorkflowRecommendation).order_by(WorkflowRecommendation.created_at.desc())
        if status is not None:
            stmt = stmt.where(WorkflowRecommendation.status == status.value)
        return list(db.scalars(stmt).all())

    def accept_recommendation(
        self,
        db: Session,
        recommendation_id: UUID,
        *,
        payload: RecommendationAcceptRequest,
        template_service: WorkflowTemplateService,
    ) -> WorkflowRecommendation:
        rec = db.get(WorkflowRecommendation, recommendation_id)
        if rec is None:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.RECOMMENDATION_NOT_FOUND,
                f"Recommendation '{recommendation_id}' was not found.",
            )
        if rec.status != WorkflowRecommendationStatus.PENDING.value:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.INVALID_RECOMMENDATION_STATE,
                f"Recommendation '{recommendation_id}' is already '{rec.status}'.",
            )

        defn = dict(rec.suggested_definition or {})
        raw_name = (
            payload.workflow_name
            or str(defn.get("name") or rec.title)
        ).strip()[:150]
        raw_steps = list(defn.get("steps") or [])

        # Fetch steps from linked pattern if recommendation is an optimization notice
        if not raw_steps and rec.workflow_pattern_id is not None:
            pattern = db.get(WorkflowPattern, rec.workflow_pattern_id)
            if pattern is not None:
                raw_steps = list((pattern.workflow_definition or {}).get("steps") or [])

        if raw_steps:
            workflow = template_service.save_workflow(
                db,
                ReusableWorkflowSaveRequest(
                    name=raw_name,
                    description=payload.description or rec.reason,
                    pattern_id=rec.workflow_pattern_id,
                    steps=raw_steps,
                    enabled=True,
                ),
            )
            rec.workflow_id = workflow.id

        rec.status = WorkflowRecommendationStatus.ACCEPTED.value
        rec.decided_at = utc_now()
        db.commit()
        db.refresh(rec)

        if self._events is not None:
            self._events.publish_sync(
                EventType.WORKFLOW_RECOMMENDATION_ACCEPTED,
                {
                    "recommendation_id": str(rec.id),
                    "workflow_id": str(rec.workflow_id) if rec.workflow_id else None,
                    "title": rec.title,
                },
            )
        return rec

    def dismiss_recommendation(
        self,
        db: Session,
        recommendation_id: UUID,
        *,
        payload: RecommendationDismissRequest | None = None,
    ) -> WorkflowRecommendation:
        rec = db.get(WorkflowRecommendation, recommendation_id)
        if rec is None:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.RECOMMENDATION_NOT_FOUND,
                f"Recommendation '{recommendation_id}' was not found.",
            )
        if rec.status != WorkflowRecommendationStatus.PENDING.value:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.INVALID_RECOMMENDATION_STATE,
                f"Recommendation '{recommendation_id}' is already '{rec.status}'.",
            )

        rec.status = WorkflowRecommendationStatus.DISMISSED.value
        rec.decided_at = utc_now()
        if payload and payload.reason:
            defn = dict(rec.suggested_definition or {})
            defn["dismissal_reason"] = payload.reason.strip()[:500]
            rec.suggested_definition = defn
        db.commit()
        db.refresh(rec)

        if self._events is not None:
            self._events.publish_sync(
                EventType.WORKFLOW_RECOMMENDATION_DISMISSED,
                {"recommendation_id": str(rec.id)},
            )
        return rec
