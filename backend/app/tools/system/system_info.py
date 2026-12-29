"""Read-only host system information tool."""

import platform
import socket
import sys
import time
from datetime import UTC, datetime
from typing import Any

import psutil

from app.core.constants import RiskLevel, ToolCategory
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult


class SystemInfoTool(ToolInterface):
    """Collect read-only operating system, CPU, and Python runtime metadata."""

    definition = ToolDefinition(
        name="system_info",
        description="Read host operating system, hardware core count, and runtime metadata.",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={"type": "object", "properties": {}},
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        boot_iso = datetime.fromtimestamp(psutil.boot_time(), tz=UTC).isoformat()

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message="Collected host system information.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data={
                "hostname": socket.gethostname(),
                "os_name": platform.system(),
                "os_release": platform.release(),
                "platform": platform.platform(),
                "architecture": platform.machine(),
                "python_version": sys.version.split()[0],
                "cpu_cores_physical": psutil.cpu_count(logical=False) or 1,
                "cpu_cores_logical": psutil.cpu_count(logical=True) or 1,
                "boot_time_utc": boot_iso,
            },
        )
