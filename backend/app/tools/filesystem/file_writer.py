"""Safe confined UTF-8 file writing tool."""

import time
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.core.exceptions import ConflictError, DomainValidationError
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.filesystem import resolve_confined_path

_ALLOWED_MODES = {"create", "overwrite", "append"}


class FileWriterTool(ToolInterface):
    """Create, append, or overwrite UTF-8 text files inside allowed workspace roots."""

    definition = ToolDefinition(
        name="file_writer",
        description="Write text files within configured workspace roots (overwrite requires approval).",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.MEDIUM,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["path", "content"],
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "mode": {"type": "string", "enum": sorted(_ALLOWED_MODES), "default": "create"},
                "create_parents": {"type": "boolean", "default": True},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        raw_path = parameters.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise DomainValidationError("'path' must be a non-empty string.")
        content = parameters.get("content")
        if not isinstance(content, str):
            raise DomainValidationError("'content' must be a string.")
        mode = str(parameters.get("mode", "create")).strip().lower()
        if mode not in _ALLOWED_MODES:
            raise DomainValidationError(f"'mode' must be one of {sorted(_ALLOWED_MODES)}.")
        create_parents = bool(parameters.get("create_parents", True))
        return {
            "path": raw_path.strip(),
            "content": content,
            "mode": mode,
            "create_parents": create_parents,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        target = resolve_confined_path(
            parameters["path"],
            context.allowed_roots,
            for_mutation=True,
        )
        mode: str = parameters["mode"]
        content: str = parameters["content"]

        if mode == "create" and target.exists():
            raise ConflictError(f"File '{target.name}' already exists.")

        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Dry-run validated {mode} operation on '{target.name}'.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"path": str(target), "mode": mode, "bytes": len(content.encode("utf-8"))},
            )

        if parameters["create_parents"]:
            target.parent.mkdir(parents=True, exist_ok=True)
        elif not target.parent.is_dir():
            raise DomainValidationError("Parent directory does not exist.")

        if mode == "append":
            with target.open("a", encoding="utf-8") as handle:
                handle.write(content)
        else:
            target.write_text(content, encoding="utf-8")

        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Completed '{mode}' write to '{target.name}'.",
            duration_ms=elapsed_ms,
            data={
                "path": str(target),
                "mode": mode,
                "size_bytes": target.stat().st_size,
            },
        )
