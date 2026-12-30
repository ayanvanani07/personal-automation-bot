"""Pydantic v2 contracts for Workflow Intelligence patterns, recommendations, feedback, and templates."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import (
    ExecutionStatus,
    WorkflowFeedbackRating,
    WorkflowPatternType,
    WorkflowRecommendationStatus,
    WorkflowRecommendationType,
)


class WorkflowPatternResponse(BaseModel):
    """Serialized detected workflow pattern with observed statistics."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_id: UUID | None
    name: str
    description: str | None
    pattern_type: WorkflowPatternType
    pattern_signature: str
    workflow_definition: dict[str, Any]
    execution_count: int
    success_count: int
    failure_count: int
    success_rate: float = 0.0
    avg_duration_ms: float | None
    last_execution_id: UUID | None
    last_executed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowRecommendationResponse(BaseModel):
    """Grounded workflow suggestion derived strictly from execution history."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_pattern_id: UUID | None
    workflow_id: UUID | None
    recommendation_type: WorkflowRecommendationType
    recommendation_key: str
    title: str
    reason: str
    estimated_benefit: str | None
    suggested_definition: dict[str, Any]
    status: WorkflowRecommendationStatus
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime


class RecommendationAcceptRequest(BaseModel):
    """User confirmation payload to convert an accepted recommendation into a reusable workflow."""

    workflow_name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=2000)


class RecommendationDismissRequest(BaseModel):
    """Optional dismissal note."""

    reason: str | None = Field(default=None, max_length=500)


class WorkflowFeedbackCreateRequest(BaseModel):
    """Record user satisfaction feedback after an automation execution."""

    execution_id: UUID
    user_rating: WorkflowFeedbackRating
    feedback_text: str | None = Field(default=None, max_length=2000)
    workflow_pattern_id: UUID | None = None
    workflow_id: UUID | None = None

    @field_validator("feedback_text")
    @classmethod
    def _clean_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class WorkflowFeedbackResponse(BaseModel):
    """Serialized execution feedback item."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_pattern_id: UUID | None
    workflow_id: UUID | None
    execution_id: UUID
    user_rating: WorkflowFeedbackRating
    feedback_text: str | None
    created_at: datetime


class ToolUsageMetric(BaseModel):
    """Aggregated real tool execution metrics across persisted runs."""

    tool_name: str
    total_runs: int
    succeeded_runs: int
    failed_runs: int
    success_rate: float
    avg_duration_ms: float | None = None
    latest_error: str | None = None


class WorkflowAnalyticsResponse(BaseModel):
    """Execution & pattern analytics grounded in actual database history."""

    total_executions: int
    completed_executions: int
    failed_executions: int
    partially_completed_executions: int
    overall_success_rate: float
    avg_execution_duration_ms: float | None
    total_patterns_detected: int
    total_reusable_workflows: int
    enabled_reusable_workflows: int
    pending_recommendations_count: int
    feedback_count: int
    feedback_breakdown: dict[str, int] = Field(default_factory=dict)
    top_tools: list[ToolUsageMetric] = Field(default_factory=list)
    recurring_failures: list[ToolUsageMetric] = Field(default_factory=list)


class ReusableWorkflowSaveRequest(BaseModel):
    """Save a pattern or validated definition as a reusable Workflow."""

    name: str = Field(..., min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    pattern_id: UUID | None = None
    steps: list[dict[str, Any]] | None = None
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Workflow name must be at least 2 characters.")
        return cleaned


class ReusableWorkflowUpdateRequest(BaseModel):
    """Update description, definition steps, or enabled state (pause/resume) on a Workflow."""

    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    steps: list[dict[str, Any]] | None = None
    enabled: bool | None = None


class ReusableWorkflowResponse(BaseModel):
    """Serialized reusable Workflow definition."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    definition: dict[str, Any]
    enabled: bool
    created_at: datetime
    updated_at: datetime


class WorkflowRunRequest(BaseModel):
    """Optional launch settings when executing a saved workflow through AutomationEngine."""

    dry_run: bool = False
    auto_start: bool = True
    approval_ids: dict[str, UUID] | None = None
    parameter_overrides: dict[str, dict[str, Any]] | None = None


class WorkflowRunResponse(BaseModel):
    """Result after validating and dispatching a reusable workflow through AutomationEngine."""

    workflow_id: UUID
    plan_id: UUID
    execution_id: UUID
    status: ExecutionStatus
    total_steps: int
    completed_steps: int
    requires_approval: bool


class WorkflowContextHint(BaseModel):
    """Concise workflow hint passed as untrusted context into AIOrchestrator."""

    pattern_id: UUID | None = None
    workflow_id: UUID | None = None
    name: str
    description: str
    tools: list[str] = Field(default_factory=list)
    success_rate: float


class WorkflowIntelligenceOverviewResponse(BaseModel):
    """Full snapshot backing the Workflow Intelligence desktop workspace."""

    analytics: WorkflowAnalyticsResponse
    patterns: list[WorkflowPatternResponse] = Field(default_factory=list)
    recommendations: list[WorkflowRecommendationResponse] = Field(default_factory=list)
    workflows: list[ReusableWorkflowResponse] = Field(default_factory=list)
    recent_feedback: list[WorkflowFeedbackResponse] = Field(default_factory=list)
