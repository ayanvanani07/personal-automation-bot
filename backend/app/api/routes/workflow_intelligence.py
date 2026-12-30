"""Phase 11 Workflow Intelligence & Reusable Workflows API endpoints."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_automation_engine,
    get_db_session,
    get_workflow_analyzer,
)
from app.automation.engine import AutomationEngine
from app.core.constants import WorkflowRecommendationStatus
from app.core.logging import request_id_var
from app.workflow_intelligence.schemas import (
    RecommendationAcceptRequest,
    RecommendationDismissRequest,
    ReusableWorkflowResponse,
    ReusableWorkflowSaveRequest,
    ReusableWorkflowUpdateRequest,
    WorkflowAnalyticsResponse,
    WorkflowFeedbackCreateRequest,
    WorkflowFeedbackResponse,
    WorkflowIntelligenceOverviewResponse,
    WorkflowPatternResponse,
    WorkflowRecommendationResponse,
    WorkflowRunRequest,
    WorkflowRunResponse,
)
from app.workflow_intelligence.workflow_analyzer import WorkflowAnalyzer

router = APIRouter()


@router.get(
    "/overview",
    response_model=WorkflowIntelligenceOverviewResponse,
    summary="Get Workflow Intelligence analytics, patterns, recommendations, and workflows",
)
def get_workflow_intelligence_overview_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> WorkflowIntelligenceOverviewResponse:
    """Return full Workflow Intelligence overview grounded in execution history."""
    return analyzer.get_overview(db)


@router.post(
    "/analyze",
    summary="Run bounded batch detection across recent automation executions",
)
def run_workflow_analysis_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> dict[str, Any]:
    """Analyze completed executions and refresh grounded workflow recommendations."""
    return analyzer.analyze_recent_executions(db)


@router.get(
    "/patterns",
    response_model=list[WorkflowPatternResponse],
    summary="List detected recurring workflow patterns",
)
def list_workflow_patterns_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> list[WorkflowPatternResponse]:
    """List repeated workflow patterns detected from execution history."""
    return analyzer.list_patterns(db)


@router.get(
    "/patterns/{pattern_id}",
    response_model=WorkflowPatternResponse,
    summary="Get details for a single detected workflow pattern",
)
def get_workflow_pattern_endpoint(
    pattern_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> WorkflowPatternResponse:
    """Retrieve pattern definition, stats, and linked reusable workflow."""
    return analyzer.get_pattern(db, pattern_id)


@router.get(
    "/recommendations",
    response_model=list[WorkflowRecommendationResponse],
    summary="List grounded workflow recommendations",
)
def list_recommendations_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
    status_filter: Annotated[
        WorkflowRecommendationStatus | None, Query(alias="status")
    ] = None,
) -> list[WorkflowRecommendationResponse]:
    """Return workflow suggestions filtered optionally by pending/accepted/dismissed status."""
    return analyzer.list_recommendations(db, status=status_filter)


@router.post(
    "/recommendations/{recommendation_id}/accept",
    response_model=WorkflowRecommendationResponse,
    summary="Confirm a recommendation and save it as a reusable workflow (never auto-runs)",
)
def accept_recommendation_endpoint(
    recommendation_id: UUID,
    payload: RecommendationAcceptRequest,
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> WorkflowRecommendationResponse:
    """Explicitly accept a workflow recommendation and persist a validated Workflow template."""
    return analyzer.accept_recommendation(db, recommendation_id, payload)


@router.post(
    "/recommendations/{recommendation_id}/dismiss",
    response_model=WorkflowRecommendationResponse,
    summary="Dismiss a recommendation permanently so it does not resurface",
)
def dismiss_recommendation_endpoint(
    recommendation_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
    payload: RecommendationDismissRequest | None = None,
) -> WorkflowRecommendationResponse:
    """Dismiss an unwanted recommendation cleanly."""
    return analyzer.dismiss_recommendation(db, recommendation_id, payload)


@router.get(
    "/feedback",
    response_model=list[WorkflowFeedbackResponse],
    summary="List collected execution feedback entries",
)
def list_feedback_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
    execution_id: Annotated[UUID | None, Query()] = None,
    pattern_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[WorkflowFeedbackResponse]:
    """Retrieve user satisfaction feedback filtered by execution or pattern."""
    return analyzer.list_feedback(
        db,
        execution_id=execution_id,
        pattern_id=pattern_id,
        limit=limit,
    )


@router.post(
    "/feedback",
    response_model=WorkflowFeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit user satisfaction feedback for a completed execution",
)
def create_feedback_endpoint(
    payload: WorkflowFeedbackCreateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> WorkflowFeedbackResponse:
    """Store user feedback cleanly without mutating security policies."""
    return analyzer.submit_feedback(db, payload)


@router.get(
    "/analytics",
    response_model=WorkflowAnalyticsResponse,
    summary="Get execution success rates, tool frequencies, and failure metrics",
)
def get_workflow_analytics_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> WorkflowAnalyticsResponse:
    """Return execution analytics grounded strictly in persisted automation history."""
    return analyzer.get_analytics(db)


@router.get(
    "/workflows",
    response_model=list[ReusableWorkflowResponse],
    summary="List saved reusable workflows",
)
def list_reusable_workflows_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> list[ReusableWorkflowResponse]:
    """Return validated reusable Workflow templates."""
    return analyzer.list_workflows(db)


@router.post(
    "/workflows",
    response_model=ReusableWorkflowResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save a pattern or validated step sequence as a reusable workflow",
)
def create_reusable_workflow_endpoint(
    payload: ReusableWorkflowSaveRequest,
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> ReusableWorkflowResponse:
    """Validate and save a reusable Workflow without executing it automatically."""
    return analyzer.save_workflow(db, payload)


@router.patch(
    "/workflows/{workflow_id}",
    response_model=ReusableWorkflowResponse,
    summary="Edit or pause/resume a saved reusable workflow",
)
def update_reusable_workflow_endpoint(
    workflow_id: UUID,
    payload: ReusableWorkflowUpdateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> ReusableWorkflowResponse:
    """Update workflow name, description, validated steps, or enabled/paused status."""
    return analyzer.update_workflow(db, workflow_id, payload)


@router.delete(
    "/workflows/{workflow_id}",
    summary="Delete a saved reusable workflow",
)
def delete_reusable_workflow_endpoint(
    workflow_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
) -> dict[str, Any]:
    """Delete a reusable Workflow when not bound to active schedule constraints."""
    deleted_id = analyzer.delete_workflow(db, workflow_id)
    return {"deleted": True, "workflow_id": str(deleted_id)}


@router.post(
    "/workflows/{workflow_id}/run",
    response_model=WorkflowRunResponse,
    summary="Execute a saved reusable workflow through PlanValidator and AutomationEngine",
)
async def run_reusable_workflow_endpoint(
    workflow_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    analyzer: Annotated[WorkflowAnalyzer, Depends(get_workflow_analyzer)],
    engine: Annotated[AutomationEngine, Depends(get_automation_engine)],
    payload: WorkflowRunRequest | None = None,
) -> WorkflowRunResponse:
    """Compile into a freshly validated AIPlan and run strictly through AutomationEngine."""
    return await analyzer.run_workflow(
        db,
        workflow_id,
        automation_engine=engine,
        payload=payload or WorkflowRunRequest(),
        request_id=request_id_var.get(),
    )
