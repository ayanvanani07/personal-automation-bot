"""Pydantic v2 schemas for plan-based automation executions (never raw tool execution)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import (
    ExecutionStatus,
    ExecutionStepStatus,
    PolicyDecision,
    RiskLevel,
)


class ExecutionCreateRequest(BaseModel):
    """Request payload for creating (and optionally starting) an execution from an AIPlan."""

    model_config = ConfigDict(extra="forbid")

    plan_id: UUID
    dry_run: bool = False
    auto_start: bool = True
    approval_ids: dict[str, UUID] = Field(default_factory=dict)


class ExecutionResumeRequest(BaseModel):
    """Request payload for resuming an AWAITING_APPROVAL or PAUSED execution."""

    approval_ids: dict[str, UUID] = Field(default_factory=dict)


class ExecutionCancelRequest(BaseModel):
    """Optional reason recorded when cancelling an active or awaiting execution."""

    reason: str | None = Field(default=None, max_length=1000)


class ExecutionRetryRequest(BaseModel):
    """Explicit retry request targeting eligible non-destructive failed steps only."""

    step_ids: list[str] | None = Field(default=None, max_length=12)
    confirm_safe_retry: bool = True


class AutomationExecutionStepResponse(BaseModel):
    """Serialized state, authorization status, timing, and bounded output for a step."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    execution_id: UUID
    plan_step_id: UUID
    task_step_id: UUID
    approval_id: UUID | None = None
    step_id: str
    sequence: int
    tool_name: str
    description: str
    raw_parameters: dict[str, Any]
    resolved_parameters: dict[str, Any] | None = None
    depends_on: list[str]
    status: ExecutionStepStatus
    risk_level: RiskLevel
    policy_decision: PolicyDecision
    requires_approval: bool
    is_destructive: bool
    approval_consumed: bool
    retry_count: int
    result_summary: str | None = None
    output_data: dict[str, Any] | list[Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    duration_ms: float | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AutomationExecutionResponse(BaseModel):
    """Serialized summary of an AutomationExecution run."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    plan_id: UUID
    conversation_id: UUID | None = None
    task_id: UUID
    status: ExecutionStatus
    current_step_id: str | None = None
    total_steps: int
    completed_steps: int
    failed_steps: int
    skipped_steps: int
    dry_run: bool
    request_id: str | None = None
    latest_event: str | None = None
    error_message: str | None = None
    recovery_note: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AutomationExecutionDetailResponse(AutomationExecutionResponse):
    """Serialized AutomationExecution including ordered step records."""

    steps: list[AutomationExecutionStepResponse] = Field(default_factory=list)
