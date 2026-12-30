"""System process listing, name filtering, app association, and protected termination tool."""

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
from app.tools.windows.exceptions import WindowsAutomationError
from app.tools.windows.process_inspector import (
    find_matching_processes,
    is_protected_process,
    verify_process_identity_for_termination,
)

_ALLOWED_ACTIONS = {"list", "inspect", "terminate"}


class ProcessManagerTool(ToolInterface):
    """Inspect active OS processes or gracefully terminate a verified non-protected PID when approved."""

    definition = ToolDefinition(
        name="process_manager",
        description="List, filter, or inspect active processes (termination is critical-risk, blocks protected processes, and requires approval).",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": sorted(_ALLOWED_ACTIONS), "default": "list"},
                "pid": {"type": "integer"},
                "name_filter": {"type": "string"},
                "expected_name": {"type": "string"},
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

        name_filter = parameters.get("name_filter")
        if name_filter is not None and not isinstance(name_filter, str):
            raise DomainValidationError("'name_filter' must be a string.")
        expected_name = parameters.get("expected_name")
        if expected_name is not None and not isinstance(expected_name, str):
            raise DomainValidationError("'expected_name' must be a string.")

        return {
            "action": action,
            "pid": pid,
            "name_filter": name_filter.strip() if isinstance(name_filter, str) and name_filter.strip() else None,
            "expected_name": expected_name.strip() if isinstance(expected_name, str) and expected_name.strip() else None,
            "limit": limit,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        action: str = parameters["action"]

        if action == "list":
            listed = find_matching_processes(
                name_filter=parameters.get("name_filter"),
                limit=parameters["limit"],
            )
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {len(listed)} active process(es).",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"count": len(listed), "processes": listed},
            )

        pid: int = parameters["pid"]
        try:
            proc = psutil.Process(pid)
            if action == "inspect":
                mem = proc.memory_info()
                proc_name = proc.name()
                protected, _ = is_protected_process(pid, proc_name)
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=f"Inspected process PID {pid}.",
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data={
                        "pid": proc.pid,
                        "name": proc_name,
                        "status": proc.status(),
                        "ppid": proc.ppid(),
                        "memory_rss_mb": round(mem.rss / (1024 * 1024), 2),
                        "cpu_percent": round(proc.cpu_percent(interval=0.0), 1),
                        "num_threads": proc.num_threads(),
                        "is_protected": protected,
                    },
                )

            verified = verify_process_identity_for_termination(
                pid,
                expected_name=parameters.get("expected_name"),
            )

            if context.dry_run:
                return ToolResult(
                    success=True,
                    tool_name=self.definition.name,
                    message=f"Dry-run validated termination of PID {pid}.",
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    data={"action": "terminate", "pid": pid, "name": verified["name"]},
                )

            proc.terminate()
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Sent terminate signal to PID {pid} ({verified['name']}).",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"action": "terminate", "pid": pid, "name": verified["name"]},
            )
        except WindowsAutomationError:
            raise
        except psutil.NoSuchProcess as exc:
            raise NotFoundError("Process", pid) from exc
        except psutil.AccessDenied as exc:
            raise PermissionDeniedError(f"Access denied inspecting/terminating PID {pid}.") from exc
