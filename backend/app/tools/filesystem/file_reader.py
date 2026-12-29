"""Safe confined UTF-8 file reading tool."""

import time
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.core.exceptions import DomainValidationError, NotFoundError
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.filesystem import resolve_confined_path

_DEFAULT_MAX_BYTES = 262_144
_HARD_MAX_BYTES = 1_048_576


class FileReaderTool(ToolInterface):
    """Read UTF-8 text files strictly within allowed workspace roots."""

    definition = ToolDefinition(
        name="file_reader",
        description="Read text file contents safely within configured workspace boundaries.",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "required": ["path"],
            "properties": {
                "path": {"type": "string", "description": "Relative or absolute path inside workspace."},
                "max_bytes": {"type": "integer", "default": _DEFAULT_MAX_BYTES},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        raw_path = parameters.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise DomainValidationError("'path' must be a non-empty string.")
        max_bytes = parameters.get("max_bytes", _DEFAULT_MAX_BYTES)
        if not isinstance(max_bytes, int) or not 1 <= max_bytes <= _HARD_MAX_BYTES:
            raise DomainValidationError(
                f"'max_bytes' must be an integer between 1 and {_HARD_MAX_BYTES}."
            )
        return {"path": raw_path.strip(), "max_bytes": max_bytes}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        target = resolve_confined_path(parameters["path"], context.allowed_roots)
        if not target.exists() or not target.is_file():
            raise NotFoundError("File", parameters["path"])

        max_bytes: int = parameters["max_bytes"]
        file_size = target.stat().st_size
        with target.open("rb") as handle:
            raw_bytes = handle.read(max_bytes)
        try:
            content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DomainValidationError("File is not valid UTF-8 text.") from exc

        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Read {len(raw_bytes)} bytes from '{target.name}'.",
            duration_ms=elapsed_ms,
            data={
                "path": str(target),
                "size_bytes": file_size,
                "truncated": file_size > max_bytes,
                "line_count": len(content.splitlines()),
                "content": content,
            },
        )
