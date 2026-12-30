"""Pydantic v2 contracts for schedule configuration, DST validation, AI proposals, and history."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.orchestration.schemas import AIPlanResponse
from app.core.constants import (
    DSTResolutionPolicy,
    ScheduleApprovalPolicy,
    ScheduleExecutionStatus,
    ScheduleMisfirePolicy,
    ScheduleStatus,
    TriggerType,
)


class DateTriggerConfig(BaseModel):
    """One-time scheduled execution trigger configuration."""

    model_config = ConfigDict(extra="forbid")

    run_at: datetime | str


class IntervalTriggerConfig(BaseModel):
    """Fixed-interval recurring trigger configuration."""

    model_config = ConfigDict(extra="forbid")

    seconds: int = Field(default=0, ge=0, le=86400 * 365)
    minutes: int = Field(default=0, ge=0, le=525600)
    hours: int = Field(default=0, ge=0, le=8760)
    days: int = Field(default=0, ge=0, le=365)
    start_date: datetime | str | None = None
    end_date: datetime | str | None = None


class CronTriggerConfig(BaseModel):
    """Cron-based recurring trigger configuration supporting 5-field crontab or fields."""

    model_config = ConfigDict(extra="forbid")

    cron_expression: str | None = Field(default=None, min_length=5, max_length=120)
    minute: str | None = Field(default=None, max_length=40)
    hour: str | None = Field(default=None, max_length=40)
    day: str | None = Field(default=None, max_length=40)
    month: str | None = Field(default=None, max_length=40)
    day_of_week: str | None = Field(default=None, max_length=40)
    start_date: datetime | str | None = None
    end_date: datetime | str | None = None


class ScheduleCreateRequest(BaseModel):
    """Create a persistent automation schedule bound to a validated AIPlan or Workflow."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    plan_id: UUID | None = None
    workflow_id: UUID | None = None
    trigger_type: TriggerType
    trigger_configuration: dict[str, Any] = Field(default_factory=dict)
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    dst_policy: DSTResolutionPolicy = DSTResolutionPolicy.EARLIER
    misfire_policy: ScheduleMisfirePolicy = ScheduleMisfirePolicy.SKIP
    grace_period_seconds: int = Field(default=300, ge=0, le=86400)
    approval_policy: ScheduleApprovalPolicy = ScheduleApprovalPolicy.WAIT_FOR_APPROVAL
    max_retries: int = Field(default=0, ge=0, le=5)
    retry_backoff_seconds: int = Field(default=30, ge=5, le=3600)
    created_by: str = Field(default="user", min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Schedule name cannot be blank.")
        return stripped


class ScheduleUpdateRequest(BaseModel):
    """Update editable schedule trigger, timezone, or execution policy fields."""

    model_config = ConfigDict(extra="forbid")

    description: str | None = Field(default=None, max_length=2000)
    plan_id: UUID | None = None
    trigger_type: TriggerType | None = None
    trigger_configuration: dict[str, Any] | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=100)
    dst_policy: DSTResolutionPolicy | None = None
    misfire_policy: ScheduleMisfirePolicy | None = None
    grace_period_seconds: int | None = Field(default=None, ge=0, le=86400)
    approval_policy: ScheduleApprovalPolicy | None = None
    max_retries: int | None = Field(default=None, ge=0, le=5)
    retry_backoff_seconds: int | None = Field(default=None, ge=5, le=3600)


class ScheduleValidateRequest(BaseModel):
    """Validate trigger syntax, IANA timezone, DST rules, and upcoming runs."""

    model_config = ConfigDict(extra="forbid")

    trigger_type: TriggerType
    trigger_configuration: dict[str, Any] = Field(default_factory=dict)
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    dst_policy: DSTResolutionPolicy = DSTResolutionPolicy.EARLIER
    preview_count: int = Field(default=5, ge=1, le=20)
    plan_id: UUID | None = None


class ScheduleUpcomingRunItem(BaseModel):
    """UTC and local timezone formatted upcoming execution timestamp."""

    utc_time: datetime
    local_time: str
    timezone: str


class ScheduleValidateResponse(BaseModel):
    """Trigger validation outcome including formatted upcoming run times."""

    valid: bool
    trigger_type: TriggerType
    timezone: str
    dst_policy: DSTResolutionPolicy
    normalized_configuration: dict[str, Any]
    next_run_at: datetime | None = None
    upcoming_runs: list[ScheduleUpcomingRunItem] = Field(default_factory=list)
    requires_approval: bool = False
    warnings: list[str] = Field(default_factory=list)


class ScheduleNextRunResponse(BaseModel):
    """Computed next scheduled execution time in UTC and configured local timezone."""

    schedule_id: UUID
    status: ScheduleStatus
    timezone: str
    next_run_at: datetime | None = None
    next_run_local: str | None = None
    upcoming_runs: list[ScheduleUpcomingRunItem] = Field(default_factory=list)


class ScheduleResponse(BaseModel):
    """Serialized persisted schedule record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_id: UUID | None = None
    plan_id: UUID | None = None
    name: str
    description: str | None = None
    trigger_type: TriggerType
    trigger_configuration: dict[str, Any]
    timezone: str
    dst_policy: DSTResolutionPolicy
    status: ScheduleStatus
    enabled: bool
    misfire_policy: ScheduleMisfirePolicy
    grace_period_seconds: int
    approval_policy: ScheduleApprovalPolicy
    max_retries: int
    retry_backoff_seconds: int
    max_frequency_seconds: int
    created_by: str
    next_run_at: datetime | None = None
    next_run_local: str | None = None
    last_run_at: datetime | None = None
    disabled_at: datetime | None = None
    last_error: str | None = None
    requires_approval: bool = False
    created_at: datetime
    updated_at: datetime


class ScheduleExecutionResponse(BaseModel):
    """Serialized execution history entry for a scheduled occurrence."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    schedule_id: UUID | None = None
    schedule_name: str
    plan_id: UUID | None = None
    execution_id: UUID | None = None
    claim_key: str
    scheduled_time: datetime
    actual_start_time: datetime | None = None
    completion_time: datetime | None = None
    execution_status: ScheduleExecutionStatus
    retry_count: int
    error_information: str | None = None
    result_summary: str | None = None
    is_misfire: bool
    recovery_reason: str | None = None
    created_at: datetime
    duration_seconds: float | None = None


class ScheduleSummaryStats(BaseModel):
    """Dashboard metrics across all persisted schedules."""

    total_schedules: int
    active_schedules: int
    paused_schedules: int
    disabled_schedules: int
    failed_schedules: int
    completed_schedules: int
    cancelled_schedules: int


class ScheduleListResponse(BaseModel):
    """Paginated schedule list bundled with scheduler dashboard counts."""

    items: list[ScheduleResponse]
    total: int
    limit: int
    offset: int
    summary: ScheduleSummaryStats


class NaturalLanguageScheduleRequest(BaseModel):
    """Request payload for proposing (never auto-creating) an AI schedule."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: UUID | None = None
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=200)

    @field_validator("message")
    @classmethod
    def _clean_nl_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Schedule prompt cannot be blank.")
        return stripped


class ScheduleProposalDraft(BaseModel):
    """Unpersisted AI-extracted schedule draft awaiting explicit user confirmation."""

    name: str
    description: str
    trigger_type: TriggerType
    trigger_configuration: dict[str, Any]
    timezone: str
    dst_policy: DSTResolutionPolicy = DSTResolutionPolicy.EARLIER
    misfire_policy: ScheduleMisfirePolicy = ScheduleMisfirePolicy.SKIP
    approval_policy: ScheduleApprovalPolicy = ScheduleApprovalPolicy.WAIT_FOR_APPROVAL
    task_instruction: str


class ScheduleAIProposalResponse(BaseModel):
    """AI natural-language schedule proposal preview (no DB schedule persisted)."""

    requires_clarification: bool = False
    clarification_question: str | None = None
    requires_confirmation: bool = True
    draft: ScheduleProposalDraft | None = None
    validated_plan: AIPlanResponse | None = None
    upcoming_runs: list[ScheduleUpcomingRunItem] = Field(default_factory=list)
    requires_approval: bool = False
    warnings: list[str] = Field(default_factory=list)
    provider_id: str
    model_id: str | None = None


class ScheduleConfirmProposalRequest(BaseModel):
    """Explicit user confirmation payload converting a validated proposal into an active schedule."""

    model_config = ConfigDict(extra="forbid")

    confirmed: bool
    name: str = Field(..., min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    plan_id: UUID
    trigger_type: TriggerType
    trigger_configuration: dict[str, Any] = Field(default_factory=dict)
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    dst_policy: DSTResolutionPolicy = DSTResolutionPolicy.EARLIER
    misfire_policy: ScheduleMisfirePolicy = ScheduleMisfirePolicy.SKIP
    grace_period_seconds: int = Field(default=300, ge=0, le=86400)
    approval_policy: ScheduleApprovalPolicy = ScheduleApprovalPolicy.WAIT_FOR_APPROVAL
    max_retries: int = Field(default=0, ge=0, le=5)
    retry_backoff_seconds: int = Field(default=30, ge=5, le=3600)
