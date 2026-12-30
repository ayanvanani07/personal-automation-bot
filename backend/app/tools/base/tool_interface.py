"""Abstract contract implemented by all Phase 3+ automation tools."""

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field

from app.core.constants import RiskLevel, ToolCategory
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_result import ToolResult


class ToolDefinition(BaseModel):
    """Static metadata describing a registered automation tool."""

    name: str
    description: str
    category: ToolCategory
    default_risk: RiskLevel
    requires_approval_by_default: bool = False
    enabled_by_default: bool = True
    timeout_seconds: float = 30.0
    supported_platforms: list[str] = Field(
        default_factory=lambda: ["win32", "linux", "darwin"]
    )
    parameters_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)


class ToolInterface(ABC):
    """Base interface separating tool behavior from the execution and policy layers."""

    definition: ToolDefinition

    @abstractmethod
    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        """Validate and normalize raw input parameters before permission checks."""

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        """Return a canonical human-readable target identifier for audit & approval snapshots."""
        source = parameters.get("source")
        destination = parameters.get("destination")
        if source is not None and destination is not None:
            return f"{source} -> {destination}"
        for key in ("path", "source", "directory", "pid", "action"):
            value = parameters.get(key)
            if value is not None:
                return str(value)
        return self.definition.name

    @abstractmethod
    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        """Execute the tool with validated parameters within ToolContext boundaries."""
