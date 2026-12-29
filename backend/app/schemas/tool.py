"""Pydantic schemas for persisted tool configurations (registry deferred to Phase 3)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import ToolCategory


class ToolCreate(BaseModel):
    """Schema for creating a tool metadata record."""

    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    category: ToolCategory
    enabled: bool = True
    configuration: dict[str, Any] | None = None


class ToolUpdate(BaseModel):
    """Schema for updating a tool metadata record."""

    description: str | None = Field(default=None, max_length=2000)
    category: ToolCategory | None = None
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
