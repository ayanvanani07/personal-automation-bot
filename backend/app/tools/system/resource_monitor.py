"""Read-only host CPU, memory, and disk resource monitor tool."""

import time
from typing import Any

import psutil

from app.core.constants import RiskLevel, ToolCategory
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult


class ResourceMonitorTool(ToolInterface):
    """Read live CPU, RAM, and workspace disk utilization via psutil."""

    definition = ToolDefinition(
        name="resource_monitor",
        description="Monitor CPU utilization, virtual memory, and workspace disk capacity.",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={"type": "object", "properties": {}},
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        cpu_percent = psutil.cpu_percent(interval=0.05)
        memory = psutil.virtual_memory()
        disk_anchor = str(context.allowed_roots[0]) if context.allowed_roots else "."
        disk = psutil.disk_usage(disk_anchor)

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message="Collected live system resource metrics.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data={
                "cpu_percent": round(cpu_percent, 1),
                "memory_total_mb": round(memory.total / (1024 * 1024), 1),
                "memory_available_mb": round(memory.available / (1024 * 1024), 1),
                "memory_percent": round(memory.percent, 1),
                "disk_path": disk_anchor,
                "disk_total_gb": round(disk.total / (1024 * 1024 * 1024), 2),
                "disk_free_gb": round(disk.free / (1024 * 1024 * 1024), 2),
                "disk_percent": round(disk.percent, 1),
            },
        )
