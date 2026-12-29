"""Pydantic schemas for workflow, schedule, and execution log persistence."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import LogLevel, TriggerType


class WorkflowCreate(BaseModel):
    """Schema for storing a workflow definition (execution deferred to Phase 4)."""

    name: str = Field(..., min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    definition: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class WorkflowUpdate(BaseModel):
    """Schema for updating a stored workflow definition."""

    description: str | None = Field(default=None, max_length=2000)
    definition: dict[str, Any] | None = None
    enabled: bool | None = None


class WorkflowResponse(BaseModel):
    """Serialized workflow persistence record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    definition: dict[str, Any]
    enabled: bool
    created_at: datetime
    updated_at: datetime


class ScheduleCreate(BaseModel):
    """Schema for storing a schedule definition (scheduler deferred to Phase 5)."""

    workflow_id: UUID
    name: str = Field(..., min_length=1, max_length=150)
    trigger_type: TriggerType = TriggerType.CRON
    trigger_configuration: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    next_run_at: datetime | None = None


class ScheduleUpdate(BaseModel):
    """Schema for updating a stored schedule definition."""

    trigger_type: TriggerType | None = None
    trigger_configuration: dict[str, Any] | None = None
    enabled: bool | None = None
    next_run_at: datetime | None = None


class ScheduleResponse(BaseModel):
    """Serialized schedule persistence record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workflow_id: UUID
    name: str
    trigger_type: TriggerType
    trigger_configuration: dict[str, Any]
    enabled: bool
    next_run_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ExecutionLogCreate(BaseModel):
    """Schema for recording an execution audit log entry."""

    task_id: UUID | None = None
    task_step_id: UUID | None = None
    level: LogLevel = LogLevel.INFO
    event_type: str = Field(..., min_length=1, max_length=100)
    message: str = Field(..., min_length=1, max_length=10000)
    metadata: dict[str, Any] | None = None


class ExecutionLogResponse(BaseModel):
    """Serialized execution audit log entry."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    task_id: UUID | None
    task_step_id: UUID | None
    level: LogLevel
    event_type: str
    message: str
    metadata: dict[str, Any] | None = Field(default=None, validation_alias="metadata_json")
    created_at: datetime
