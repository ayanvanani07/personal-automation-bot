"""Safe confined file metadata, copy, move, and delete tool."""

import shutil
import time
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.core.exceptions import DomainValidationError, NotFoundError
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.filesystem import resolve_confined_path

_ALLOWED_ACTIONS = {"stat", "copy", "move", "delete"}


class FileManagerTool(ToolInterface):
    """Inspect, copy, move, or delete files inside configured workspace boundaries."""

    definition = ToolDefinition(
        name="file_manager",
        description="Inspect file metadata or copy/move/delete files (mutations require approval).",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["action", "source"],
            "properties": {
                "action": {"type": "string", "enum": sorted(_ALLOWED_ACTIONS)},
                "source": {"type": "string"},
                "destination": {"type": "string"},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action", "")).strip().lower()
        if action not in _ALLOWED_ACTIONS:
            raise DomainValidationError(f"'action' must be one of {sorted(_ALLOWED_ACTIONS)}.")
        source = parameters.get("source")
        if not isinstance(source, str) or not source.strip():
            raise DomainValidationError("'source' must be a non-empty string.")
        destination = parameters.get("destination")
        if action in {"copy", "move"} and (
            not isinstance(destination, str) or not destination.strip()
        ):
            raise DomainValidationError(
                f"'destination' is required for '{action}' action."
            )
        return {
            "action": action,
            "source": source.strip(),
            "destination": destination.strip() if isinstance(destination, str) else None,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        action: str = parameters["action"]
        mutates_source = action in {"move", "delete"}
        source_path = resolve_confined_path(
            parameters["source"],
            context.allowed_roots,
            for_mutation=mutates_source,
        )
        if not source_path.exists() or not source_path.is_file():
            raise NotFoundError("File", parameters["source"])

        if action == "stat":
            stat = source_path.stat()
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Inspected '{source_path.name}'.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={
                    "path": str(source_path),
                    "size_bytes": stat.st_size,
                    "modified_epoch": stat.st_mtime,
                },
            )

        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Dry-run validated '{action}' on '{source_path.name}'.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"action": action, "source": str(source_path)},
            )

        if action == "delete":
            source_path.unlink()
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Deleted '{source_path.name}'.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"action": action, "deleted_path": str(source_path)},
            )

        dest_path = resolve_confined_path(
            parameters["destination"],
            context.allowed_roots,
            for_mutation=True,
        )
        if dest_path == source_path:
            raise DomainValidationError("Source and destination paths must differ.")
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if action == "copy":
            shutil.copy2(source_path, dest_path)
        else:
            shutil.move(str(source_path), str(dest_path))

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Completed '{action}' to '{dest_path.name}'.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data={
                "action": action,
                "source": str(source_path),
                "destination": str(dest_path),
            },
        )
