"""System process listing, inspection, and approval-gated termination tool."""

import time
from typing import Any

import psutil

from app.core.constants import RiskLevel, ToolCategory
from app.core.exceptions import (
    DomainValidationError,
    NotFoundError,
    PermissionDeniedError,
)
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult

_ALLOWED_ACTIONS = {"list", "inspect", "terminate"}


class ProcessManagerTool(ToolInterface):
    """Inspect active OS processes or terminate a target PID when approved."""

    definition = ToolDefinition(
        name="process_manager",
        description="List or inspect processes (termination is critical-risk and requires approval).",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": sorted(_ALLOWED_ACTIONS), "default": "list"},
                "pid": {"type": "integer"},
                "limit": {"type": "integer", "default": 20},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action", "list")).strip().lower()
        if action not in _ALLOWED_ACTIONS:
            raise DomainValidationError(f"'action' must be one of {sorted(_ALLOWED_ACTIONS)}.")

        limit = parameters.get("limit", 20)
        if not isinstance(limit, int) or not 1 <= limit <= 100:
            raise DomainValidationError("'limit' must be an integer between 1 and 100.")

        pid = parameters.get("pid")
        if action in {"inspect", "terminate"} and (not isinstance(pid, int) or pid <= 0):
            raise DomainValidationError(f"'pid' must be a positive integer for '{action}'.")

        return {"action": action, "pid": pid, "limit": limit}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        action: str = parameters["action"]

        if action == "list":
            processes: list[dict[str, Any]] = []
            for proc in psutil.process_iter(["pid", "name", "status", "memory_percent"]):
                try:
                    info = proc.info
                    processes.append(
                        {
                            "pid": info["pid"],
                            "name": info.get("name") or "unknown",
                            "status": info.get("status") or "unknown",
                            "memory_percent": round(info.get("memory_percent") or 0.0, 2),
                        }
                    )
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue

            processes.sort(key=lambda item: item["memory_percent"], reverse=True)
            limited = processes[: parameters["limit"]]
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {len(limited)} active process(es).",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"count": len(limited), "processes": limited},
            )

        pid: int = parameters["pid"]
        try:
            proc = psutil.Process(pid)
            if action == "inspect":
                mem = proc.memory_info()
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=f"Inspected process PID {pid}.",
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data={
                        "pid": proc.pid,
                        "name": proc.name(),
                        "status": proc.status(),
                        "memory_rss_mb": round(mem.rss / (1024 * 1024), 2),
                        "num_threads": proc.num_threads(),
                    },
                )

            if context.dry_run:
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=f"Dry-run validated termination of PID {pid}.",
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data={"action": "terminate", "pid": pid, "name": proc.name()},
                )

            proc_name = proc.name()
            proc.terminate()
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Sent terminate signal to PID {pid} ({proc_name}).",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"action": "terminate", "pid": pid, "name": proc_name},
            )
        except psutil.NoSuchProcess as exc:
            raise NotFoundError("Process", pid) from exc
        except psutil.AccessDenied as exc:
            raise PermissionDeniedError(f"Access denied inspecting/terminating PID {pid}.") from exc
