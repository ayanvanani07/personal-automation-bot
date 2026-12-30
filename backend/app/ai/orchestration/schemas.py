"""Pydantic v2 contracts for AI orchestration, intent understanding, context, and planning."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import (
    AIPlanStatus,
    OrchestrationIntent,
    PlanComplexity,
    PolicyDecision,
    RiskLevel,
    ToolCategory,
)


class UnderstandRequest(BaseModel):
    """Request payload for POST /api/v1/ai/understand."""

    message: str = Field(..., min_length=1, max_length=10000)
    conversation_id: UUID | None = None
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=200)

    @field_validator("message")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Request message cannot be blank.")
        return stripped


class PlanRequest(BaseModel):
    """Request payload for POST /api/v1/ai/plan."""

    message: str = Field(..., min_length=1, max_length=10000)
    conversation_id: UUID | None = None
    task_id: UUID | None = None
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=200)

    @field_validator("message")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Plan prompt message cannot be blank.")
        return stripped


class ChatOrchestrationRequest(BaseModel):
    """Request payload for POST /api/v1/ai/chat."""

    message: str = Field(..., min_length=1, max_length=10000)
    conversation_id: UUID | None = None
    task_id: UUID | None = None
    title: str | None = Field(default=None, max_length=255)
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=200)

    @field_validator("message")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Chat message cannot be blank.")
        return stripped


class ContinueConversationRequest(BaseModel):
    """Request payload for POST /api/v1/ai/conversations/{conversation_id}/continue."""

    message: str = Field(..., min_length=1, max_length=10000)
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=200)

    @field_validator("message")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Continuation message cannot be blank.")
        return stripped


class IntentClassificationResult(BaseModel):
    """Validated AI classification of user intent, entities, and missing fields."""

    model_config = ConfigDict(extra="ignore")

    intent: OrchestrationIntent
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    entities: dict[str, Any] = Field(default_factory=dict)
    required_parameters: list[str] = Field(default_factory=list)
    missing_parameters: list[str] = Field(default_factory=list)
    requires_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=1000)
    reasoning: str = Field(default="", max_length=1000)


class ToolSummaryForAI(BaseModel):
    """Minimum safe tool specification exposed to AI orchestration prompts."""

    name: str
    description: str
    category: ToolCategory
    enabled: bool
    default_risk: RiskLevel
    requires_approval_by_default: bool
    parameters_schema: dict[str, Any] = Field(default_factory=dict)


class ConversationContextSnapshot(BaseModel):
    """Bounded conversation, parameter, tool, and provider snapshot."""

    conversation_id: UUID | None = None
    recent_messages: list[dict[str, str]] = Field(default_factory=list)
    collected_parameters: dict[str, Any] = Field(default_factory=dict)
    pending_clarification_question: str | None = None
    active_task: dict[str, Any] | None = None
    available_tools: list[ToolSummaryForAI] = Field(default_factory=list)
    memory_context: list[dict[str, Any]] = Field(default_factory=list)
    workflow_context: list[dict[str, Any]] = Field(default_factory=list)
    active_provider_id: str
    active_model_id: str | None = None
    history_truncated: bool = False


class PlanStepProposal(BaseModel):
    """Unverified LLM-proposed plan step before deterministic server validation."""

    model_config = ConfigDict(extra="ignore")

    step_id: str = Field(..., min_length=1, max_length=64)
    tool_name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(..., min_length=1, max_length=2000)
    parameters: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    # Intentionally accepted as untrusted metadata from LLM and ALWAYS overwritten server-side.
    risk_level: str | None = None
    requires_approval: bool | None = None


class AIPlanProposal(BaseModel):
    """Raw structured plan payload returned by AI provider before validation."""

    model_config = ConfigDict(extra="ignore")

    summary: str = Field(..., min_length=1, max_length=500)
    requires_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=1000)
    collected_parameters: dict[str, Any] = Field(default_factory=dict)
    missing_parameters: list[str] = Field(default_factory=list)
    estimated_complexity: PlanComplexity = PlanComplexity.LOW
    user_explanation: str = Field(..., min_length=1, max_length=4000)
    steps: list[PlanStepProposal] = Field(default_factory=list)


class ValidatedPlanStep(BaseModel):
    """Server-verified step with deterministic RiskClassifier and PolicyEngine fields."""

    step_id: str
    sequence: int
    tool_name: str
    description: str
    parameters: dict[str, Any]
    depends_on: list[str]
    risk_level: RiskLevel
    policy_decision: PolicyDecision
    requires_approval: bool
    policy_reason: str | None = None
    validation_status: Literal["valid", "blocked", "invalid"]


class AIPlanStepResponse(BaseModel):
    """Serialized persisted plan step."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    plan_id: UUID
    step_id: str
    sequence: int
    tool_name: str
    description: str
    parameters: dict[str, Any]
    depends_on: list[str]
    risk_level: RiskLevel
    policy_decision: PolicyDecision
    requires_approval: bool
    policy_reason: str | None = None
    validation_status: Literal["valid", "blocked", "invalid"]
    created_at: datetime


class AIPlanResponse(BaseModel):
    """Complete persisted structured AI plan with validation and policy classifications."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    intent: OrchestrationIntent
    confidence: float
    user_request: str
    summary: str
    user_explanation: str
    status: AIPlanStatus
    estimated_complexity: PlanComplexity
    requires_clarification: bool
    clarification_question: str | None = None
    collected_parameters: dict[str, Any] | None = None
    missing_parameters: list[str] | None = None
    validation_errors: list[str] | None = None
    provider_id: str | None = None
    model_id: str | None = None
    is_validated: bool
    cancelled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    steps: list[AIPlanStepResponse] = Field(default_factory=list)


class PlanValidationResponse(BaseModel):
    """Outcome of explicit server-side plan validation or re-validation."""

    plan_id: UUID
    is_valid: bool
    status: AIPlanStatus
    has_approval_required_steps: bool
    has_blocked_steps: bool
    errors: list[str] = Field(default_factory=list)
    plan: AIPlanResponse


class UnderstandResponse(BaseModel):
    """Response payload for POST /api/v1/ai/understand."""

    conversation_id: UUID | None = None
    classification: IntentClassificationResult
    relevant_tools: list[ToolSummaryForAI] = Field(default_factory=list)
    provider_id: str
    model_id: str | None = None


class ChatOrchestrationResponse(BaseModel):
    """Unified chat + intent understanding + validated plan preview response."""

    conversation_id: UUID
    user_message_id: UUID
    assistant_message_id: UUID
    assistant_message: str
    classification: IntentClassificationResult
    plan: AIPlanResponse | None = None
    provider_id: str
    model_id: str | None = None
