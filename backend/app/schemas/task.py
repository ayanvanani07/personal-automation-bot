"""Pydantic schemas for tasks and task steps."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import TaskStatus, TaskStepStatus


class TaskStepCreate(BaseModel):
    """Schema for creating an ordered task step."""

    sequence: int = Field(..., ge=1)
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    input_data: dict[str, Any] | None = None

    @field_validator("name")
    @classmethod
    def _normalize_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Task step name cannot be blank.")
        return stripped


class TaskStepResponse(BaseModel):
    """Serialized task step response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    sequence: int
    name: str
    description: str | None
    status: TaskStepStatus
    input_data: dict[str, Any] | None
    output_data: dict[str, Any] | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class TaskCreate(BaseModel):
    """Schema for creating a persistent task."""

    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    conversation_id: UUID | None = None
    priority: int = Field(default=5, ge=1, le=10)
    steps: list[TaskStepCreate] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def _normalize_title(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Task title cannot be blank.")
        return stripped

    @field_validator("steps")
    @classmethod
    def _validate_unique_sequences(cls, steps: list[TaskStepCreate]) -> list[TaskStepCreate]:
        sequences = [step.sequence for step in steps]
        if len(sequences) != len(set(sequences)):
            raise ValueError("Task steps must have unique sequence numbers.")
        return steps


class TaskUpdate(BaseModel):
    """Schema for updating task metadata or status."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    status: TaskStatus | None = None
    priority: int | None = Field(default=None, ge=1, le=10)
    error_message: str | None = Field(default=None, max_length=5000)

    @field_validator("title")
    @classmethod
    def _normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Task title cannot be blank.")
        return stripped


class TaskResponse(BaseModel):
    """Serialized task summary response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID | None
    title: str
    description: str | None
    status: TaskStatus
    priority: int
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class TaskDetailResponse(TaskResponse):
    """Serialized task detail response including ordered steps."""

    steps: list[TaskStepResponse] = Field(default_factory=list)
