"""Safe confined file search tool."""

import time
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.core.exceptions import DomainValidationError, NotFoundError
from app.core.security import is_protected_path
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.filesystem import resolve_confined_path

_DEFAULT_MAX_RESULTS = 50
_HARD_MAX_RESULTS = 200


class FileSearchTool(ToolInterface):
    """Search for files by glob pattern and optional text content inside workspace roots."""

    definition = ToolDefinition(
        name="file_search",
        description="Search files by filename pattern and optional substring within workspace.",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {
                "directory": {"type": "string", "default": "."},
                "pattern": {"type": "string", "default": "*"},
                "contains": {"type": "string"},
                "max_results": {"type": "integer", "default": _DEFAULT_MAX_RESULTS},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        directory = str(parameters.get("directory", ".")).strip() or "."
        pattern = str(parameters.get("pattern", "*")).strip() or "*"
        contains = parameters.get("contains")
        if contains is not None and not isinstance(contains, str):
            raise DomainValidationError("'contains' must be a string when provided.")
        max_results = parameters.get("max_results", _DEFAULT_MAX_RESULTS)
        if not isinstance(max_results, int) or not 1 <= max_results <= _HARD_MAX_RESULTS:
            raise DomainValidationError(
                f"'max_results' must be between 1 and {_HARD_MAX_RESULTS}."
            )
        return {
            "directory": directory,
            "pattern": pattern,
            "contains": contains.lower() if contains else None,
            "max_results": max_results,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        base_dir = resolve_confined_path(parameters["directory"], context.allowed_roots)
        if not base_dir.is_dir():
            raise NotFoundError("Directory", parameters["directory"])

        matches: list[dict[str, Any]] = []
        pattern: str = parameters["pattern"]
        contains: str | None = parameters["contains"]
        max_results: int = parameters["max_results"]

        for candidate in sorted(base_dir.rglob(pattern)):
            if is_protected_path(candidate) or not candidate.is_file():
                continue
            if contains is not None:
                try:
                    with candidate.open("rb") as handle:
                        text = handle.read(262_144).decode("utf-8", errors="ignore")
                except OSError:
                    continue
                if contains not in text.lower():
                    continue
            matches.append(
                {
                    "path": str(candidate),
                    "name": candidate.name,
                    "size_bytes": candidate.stat().st_size,
                }
            )
            if len(matches) >= max_results:
                break

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Found {len(matches)} matching file(s).",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data={"directory": str(base_dir), "count": len(matches), "matches": matches},
        )
