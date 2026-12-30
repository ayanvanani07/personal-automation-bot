"""Read-only host CPU, memory, and disk partition resource monitor tool."""

import time
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.windows.system_controller import collect_expanded_disk_resources


class ResourceMonitorTool(ToolInterface):
    """Read live CPU, RAM, workspace disk, and local partition capacity metrics."""

    definition = ToolDefinition(
        name="resource_monitor",
        description="Monitor CPU utilization, virtual memory, workspace disk usage, and fixed partition capacity.",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={"type": "object", "properties": {}},
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        data = collect_expanded_disk_resources(context.allowed_roots)
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message="Collected live system resource metrics.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data=data,
        )
