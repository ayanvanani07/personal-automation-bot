"""Read-only host system information tool with expanded Phase 7 Windows telemetry."""

import time
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.windows.desktop_session import DesktopSessionService
from app.tools.windows.system_controller import collect_expanded_system_info


class SystemInfoTool(ToolInterface):
    """Collect read-only operating system, CPU model, session, battery, and adapter metadata."""

    definition = ToolDefinition(
        name="system_info",
        description="Read host operating system, CPU model, battery, network link status, desktop session availability, and runtime metadata.",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={"type": "object", "properties": {}},
    )

    def __init__(self, session_service: DesktopSessionService | None = None) -> None:
        self._session_service = session_service

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        return {}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        data = collect_expanded_system_info(self._session_service)
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message="Collected host system information.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data=data,
        )
