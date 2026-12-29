"""Standardized result payload returned by automation tools."""

from typing import Any

from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    """Structured outcome returned from any ToolInterface execution."""

    success: bool
    tool_name: str
    data: dict[str, Any] | list[Any] | None = None
    message: str = ""
    error: str | None = None
    duration_ms: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)
