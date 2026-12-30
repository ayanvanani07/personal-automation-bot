"""Pydantic schemas for persisted approval records and interactive decisions."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import ApprovalStatus


class ApprovalCreate(BaseModel):
    """Schema for recording an approval request snapshot."""

    task_id: UUID
    task_step_id: UUID | None = None
    action_type: str = Field(..., min_length=1, max_length=100)
    target: str = Field(..., min_length=1, max_length=512)
    parameters_snapshot: dict[str, Any] = Field(default_factory=dict)


class ApprovalUpdate(BaseModel):
    """Schema for updating an approval status."""

    status: ApprovalStatus
    rejection_reason: str | None = Field(default=None, max_length=2000)


class ApprovalRejectRequest(BaseModel):
    """Optional rejection reason supplied when rejecting a pending approval."""

    reason: str | None = Field(default=None, max_length=2000)


class ApprovalResponse(BaseModel):
    """Serialized approval request record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    task_step_id: UUID | None
    action_type: str
    target: str
    parameters_snapshot: dict[str, Any]
    status: ApprovalStatus
    requested_at: datetime
    decided_at: datetime | None
    consumed_at: datetime | None = None
    expires_at: datetime | None = None
    rejection_reason: str | None
