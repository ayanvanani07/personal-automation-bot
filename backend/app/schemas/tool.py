"""Pydantic schemas for tool metadata, runtime inspection, and gated execution."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import PolicyDecision, RiskLevel, ToolCategory


class ToolCreate(BaseModel):
    """Schema for creating a tool metadata record."""

    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    category: ToolCategory
    enabled: bool = True
    configuration: dict[str, Any] | None = None


class ToolUpdate(BaseModel):
    """Schema for updating operational tool enablement or configuration."""

    enabled: bool | None = None
    configuration: dict[str, Any] | None = None


class ToolResponse(BaseModel):
    """Serialized tool persistence record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    category: ToolCategory
    enabled: bool
    configuration: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class ToolRuntimeResponse(ToolResponse):
    """Tool metadata merged with live registry risk and schema definitions."""

    default_risk: RiskLevel
    requires_approval_by_default: bool
    enabled_by_default: bool = True
    timeout_seconds: float = 30.0
    supported_platforms: list[str] = Field(default_factory=list)
    parameters_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)


class ToolExecuteRequest(BaseModel):
    """Request payload to execute a registered tool safely."""

    parameters: dict[str, Any] = Field(default_factory=dict)
    task_id: UUID | None = None
    approval_id: UUID | None = None
    dry_run: bool = False


class ToolExecuteResponse(BaseModel):
    """Outcome of gated tool execution or pending approval creation."""

    status: Literal["executed", "awaiting_approval"]
    tool_name: str
    risk_level: RiskLevel
    policy_decision: PolicyDecision
    approval_id: UUID | None = None
    message: str
    result: dict[str, Any] | None = None
