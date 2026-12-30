"""Top-level WorkflowAnalyzer coordinating detection, recommendations, templates, and context."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.orchestration.plan_validator import PlanValidator
from app.automation.engine import AutomationEngine
from app.core.config import Settings
from app.core.constants import (
    WorkflowIntelligenceErrorCode,
    WorkflowRecommendationStatus,
)
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.workflow import Workflow
from app.models.workflow_intelligence import WorkflowPattern
from app.workflow_intelligence.exceptions import WorkflowIntelligenceError
from app.workflow_intelligence.schemas import (
    RecommendationAcceptRequest,
    RecommendationDismissRequest,
    ReusableWorkflowResponse,
    ReusableWorkflowSaveRequest,
    ReusableWorkflowUpdateRequest,
    WorkflowAnalyticsResponse,
    WorkflowContextHint,
    WorkflowFeedbackCreateRequest,
    WorkflowFeedbackResponse,
    WorkflowIntelligenceOverviewResponse,
    WorkflowPatternResponse,
    WorkflowRecommendationResponse,
    WorkflowRunRequest,
    WorkflowRunResponse,
)
from app.workflow_intelligence.workflow_feedback import WorkflowFeedbackService
from app.workflow_intelligence.workflow_metrics import WorkflowMetricsService
from app.workflow_intelligence.workflow_optimizer import WorkflowOptimizer
from app.workflow_intelligence.workflow_pattern_detector import WorkflowPatternDetector
from app.workflow_intelligence.workflow_recommender import WorkflowRecommender
from app.workflow_intelligence.workflow_templates import WorkflowTemplateService


def _serialize_pattern(row: WorkflowPattern) -> WorkflowPatternResponse:
    rate = (
        round(row.success_count / row.execution_count, 3)
        if row.execution_count > 0
        else 0.0
    )
    return WorkflowPatternResponse(
        id=row.id,
        workflow_id=row.workflow_id,
        name=row.name,
        description=row.description,
        pattern_type=row.pattern_type,  # type: ignore[arg-type]
        pattern_signature=row.pattern_signature,
        workflow_definition=dict(row.workflow_definition or {}),
        execution_count=row.execution_count,
        success_count=row.success_count,
        failure_count=row.failure_count,
        success_rate=rate,
        avg_duration_ms=row.avg_duration_ms,
        last_execution_id=row.last_execution_id,
        last_executed_at=row.last_executed_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class WorkflowAnalyzer:
    """Coordinate batch pattern detection, recommendation generation, feedback, and templates."""

    def __init__(
        self,
        *,
        settings: Settings,
        plan_validator: PlanValidator,
        event_manager: EventManager | None = None,
    ) -> None:
        self._settings = settings
        self._events = event_manager
        self._detector = WorkflowPatternDetector(event_manager=event_manager)
        self._optimizer = WorkflowOptimizer()
        self._recommender = WorkflowRecommender(
            optimizer=self._optimizer,
            event_manager=event_manager,
        )
        self._feedback = WorkflowFeedbackService(event_manager=event_manager)
        self._metrics = WorkflowMetricsService()
        self._templates = WorkflowTemplateService(validator=plan_validator)

    @property
    def templates(self) -> WorkflowTemplateService:
        return self._templates

    def analyze_recent_executions(
        self,
        db: Session,
        *,
        min_occurrences: int | None = None,
        emit_event: bool = True,
    ) -> dict[str, Any]:
        """Run bounded batch pattern detection and grounded recommendation generation."""
        if not self._settings.workflow_intelligence_enabled:
            return {"patterns_count": 0, "recommendations_synced": 0}

        threshold = min_occurrences or self._settings.workflow_min_pattern_occurrences
        patterns = self._detector.detect_and_sync_patterns(
            db,
            min_occurrences=max(2, threshold),
        )
        recs = self._recommender.sync_recommendations(db, patterns)
        if emit_event and self._events is not None:
            self._events.publish_sync(
                EventType.WORKFLOW_ANALYTICS_UPDATED,
                {
                    "patterns_count": len(patterns),
                    "recommendations_count": len(recs),
                },
            )
        return {"patterns_count": len(patterns), "recommendations_synced": len(recs)}

    def list_patterns(self, db: Session) -> list[WorkflowPatternResponse]:
        rows = list(
            db.scalars(
                select(WorkflowPattern).order_by(
                    WorkflowPattern.execution_count.desc(),
                    WorkflowPattern.updated_at.desc(),
                )
            ).all()
        )
        return [_serialize_pattern(row) for row in rows]

    def get_pattern(self, db: Session, pattern_id: UUID) -> WorkflowPatternResponse:
        row = db.get(WorkflowPattern, pattern_id)
        if row is None:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.PATTERN_NOT_FOUND,
                f"WorkflowPattern '{pattern_id}' was not found.",
            )
        return _serialize_pattern(row)

    def list_recommendations(
        self,
        db: Session,
        *,
        status: WorkflowRecommendationStatus | None = None,
    ) -> list[WorkflowRecommendationResponse]:
        rows = self._recommender.list_recommendations(db, status=status)
        return [WorkflowRecommendationResponse.model_validate(r) for r in rows]

    def accept_recommendation(
        self,
        db: Session,
        recommendation_id: UUID,
        payload: RecommendationAcceptRequest,
    ) -> WorkflowRecommendationResponse:
        row = self._recommender.accept_recommendation(
            db,
            recommendation_id,
            payload=payload,
            template_service=self._templates,
        )
        return WorkflowRecommendationResponse.model_validate(row)

    def dismiss_recommendation(
        self,
        db: Session,
        recommendation_id: UUID,
        payload: RecommendationDismissRequest | None = None,
    ) -> WorkflowRecommendationResponse:
        row = self._recommender.dismiss_recommendation(
            db,
            recommendation_id,
            payload=payload,
        )
        return WorkflowRecommendationResponse.model_validate(row)

    def submit_feedback(
        self,
        db: Session,
        payload: WorkflowFeedbackCreateRequest,
    ) -> WorkflowFeedbackResponse:
        row = self._feedback.submit_feedback(db, payload)
        # Re-evaluate pending recommendations conservatively with latest feedback
        all_patterns = list(db.scalars(select(WorkflowPattern)).all())
        if all_patterns:
            self._recommender.sync_recommendations(db, all_patterns)
        return WorkflowFeedbackResponse.model_validate(row)

    def list_feedback(
        self,
        db: Session,
        *,
        execution_id: UUID | None = None,
        pattern_id: UUID | None = None,
        limit: int = 50,
    ) -> list[WorkflowFeedbackResponse]:
        rows = self._feedback.list_feedback(
            db,
            execution_id=execution_id,
            pattern_id=pattern_id,
            limit=limit,
        )
        return [WorkflowFeedbackResponse.model_validate(r) for r in rows]

    def get_analytics(self, db: Session) -> WorkflowAnalyticsResponse:
        return self._metrics.compute_analytics(db)

    def get_overview(self, db: Session) -> WorkflowIntelligenceOverviewResponse:
        return WorkflowIntelligenceOverviewResponse(
            analytics=self.get_analytics(db),
            patterns=self.list_patterns(db),
            recommendations=self.list_recommendations(db),
            workflows=[
                ReusableWorkflowResponse.model_validate(w)
                for w in self._templates.list_workflows(db)
            ],
            recent_feedback=self.list_feedback(db, limit=25),
        )

    def list_workflows(self, db: Session) -> list[ReusableWorkflowResponse]:
        return [
            ReusableWorkflowResponse.model_validate(w)
            for w in self._templates.list_workflows(db)
        ]

    def save_workflow(
        self,
        db: Session,
        payload: ReusableWorkflowSaveRequest,
    ) -> ReusableWorkflowResponse:
        row = self._templates.save_workflow(db, payload)
        return ReusableWorkflowResponse.model_validate(row)

    def update_workflow(
        self,
        db: Session,
        workflow_id: UUID,
        payload: ReusableWorkflowUpdateRequest,
    ) -> ReusableWorkflowResponse:
        row = self._templates.update_workflow(db, workflow_id, payload)
        return ReusableWorkflowResponse.model_validate(row)

    def delete_workflow(self, db: Session, workflow_id: UUID) -> UUID:
        return self._templates.delete_workflow(db, workflow_id)

    async def run_workflow(
        self,
        db: Session,
        workflow_id: UUID,
        *,
        automation_engine: AutomationEngine,
        payload: WorkflowRunRequest,
        request_id: str | None = None,
    ) -> WorkflowRunResponse:
        return await self._templates.run_workflow(
            db,
            workflow_id,
            automation_engine=automation_engine,
            payload=payload,
            request_id=request_id,
        )

    def build_context_hints(
        self,
        db: Session,
        *,
        query: str,
        limit: int = 4,
    ) -> list[WorkflowContextHint]:
        """Return bounded relevant reusable workflows and detected patterns for AI context."""
        tokens = [t.strip().lower() for t in query.split() if len(t.strip()) >= 2]
        hints: list[WorkflowContextHint] = []

        workflows = list(
            db.scalars(
                select(Workflow)
                .where(Workflow.enabled.is_(True))
                .order_by(Workflow.updated_at.desc())
                .limit(20)
            ).all()
        )
        for wf in workflows:
            defn = dict(wf.definition or {})
            tools = [str(t) for t in (defn.get("tools") or [])]
            haystack = f"{wf.name} {wf.description or ''} {' '.join(tools)}".lower()
            if not tokens or any(tok in haystack for tok in tokens):
                hints.append(
                    WorkflowContextHint(
                        workflow_id=wf.id,
                        name=wf.name,
                        description=(wf.description or "")[:200],
                        tools=tools[:8],
                        success_rate=1.0,
                    )
                )
            if len(hints) >= limit:
                return hints

        patterns = list(
            db.scalars(
                select(WorkflowPattern)
                .order_by(WorkflowPattern.execution_count.desc())
                .limit(20)
            ).all()
        )
        for pat in patterns:
            if pat.workflow_id is not None:
                continue
            defn = dict(pat.workflow_definition or {})
            tools = [str(t) for t in (defn.get("tools") or [])]
            haystack = f"{pat.name} {pat.description or ''} {' '.join(tools)}".lower()
            if not tokens or any(tok in haystack for tok in tokens):
                rate = (
                    round(pat.success_count / pat.execution_count, 3)
                    if pat.execution_count > 0
                    else 0.0
                )
                hints.append(
                    WorkflowContextHint(
                        pattern_id=pat.id,
                        name=pat.name,
                        description=(pat.description or "")[:200],
                        tools=tools[:8],
                        success_rate=rate,
                    )
                )
            if len(hints) >= limit:
                break

        return hints
