"""Safe confined directory listing, creation, and deletion tool."""

import time
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.core.exceptions import ConflictError, DomainValidationError, NotFoundError
from app.core.security import is_protected_path
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.filesystem import resolve_confined_path

_ALLOWED_ACTIONS = {"list", "create", "delete"}


class DirectoryManagerTool(ToolInterface):
    """List, create, or remove empty directories inside allowed workspace boundaries."""

    definition = ToolDefinition(
        name="directory_manager",
        description="List, create, or remove empty directories within workspace boundaries.",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": sorted(_ALLOWED_ACTIONS), "default": "list"},
                "path": {"type": "string", "default": "."},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action", "list")).strip().lower()
        if action not in _ALLOWED_ACTIONS:
            raise DomainValidationError(f"'action' must be one of {sorted(_ALLOWED_ACTIONS)}.")
        raw_path = str(parameters.get("path", ".")).strip() or "."
        return {"action": action, "path": raw_path}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        action: str = parameters["action"]
        target = resolve_confined_path(
            parameters["path"],
            context.allowed_roots,
            for_mutation=(action in {"create", "delete"}),
        )

        if action == "list":
            if not target.exists() or not target.is_dir():
                raise NotFoundError("Directory", parameters["path"])
            entries = [
                {
                    "name": entry.name,
                    "type": "directory" if entry.is_dir() else "file",
                    "size_bytes": entry.stat().st_size if entry.is_file() else None,
                }
                for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
                if not is_protected_path(entry)
            ]
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Listed {len(entries)} entries in '{target.name}'.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"path": str(target), "entries": entries},
            )

        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Dry-run validated directory '{action}' on '{target.name}'.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"action": action, "path": str(target)},
            )

        if action == "create":
            target.mkdir(parents=True, exist_ok=True)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Directory '{target.name}' ready.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"action": action, "path": str(target)},
            )

        if not target.exists() or not target.is_dir():
            raise NotFoundError("Directory", parameters["path"])
        try:
            target.rmdir()
        except OSError as exc:
            raise ConflictError("Only empty directories can be deleted.") from exc

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Removed empty directory '{target.name}'.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data={"action": action, "path": str(target)},
        )
