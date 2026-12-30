"""Approval-gated confined batch file organizer with explicit collision-safe guarantees."""

import shutil
import time
from pathlib import Path
from typing import Any

from app.core.constants import RiskLevel, ToolCategory, WindowsErrorCode
from app.core.exceptions import DomainValidationError, NotFoundError
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.filesystem import resolve_confined_path
from app.tools.filesystem.filesystem_inspector import (
    build_collision_safe_destination,
    classify_extension_category,
)
from app.tools.windows.exceptions import WindowsAutomationError

_ALLOWED_POLICIES = {"rename", "skip", "fail"}
_MAX_BATCH_OPS = 100


class FilesystemOrganizerTool(ToolInterface):
    """Execute user-approved deterministic file organization inside confined workspace roots."""

    definition = ToolDefinition(
        name="filesystem_organizer",
        description="Execute approved batch file organization with collision-safe destination handling and zero silent overwrites.",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.HIGH,
        requires_approval_by_default=True,
        enabled_by_default=False,
        timeout_seconds=60.0,
        parameters_schema={
            "type": "object",
            "required": ["directory"],
            "properties": {
                "directory": {"type": "string"},
                "collision_policy": {
                    "type": "string",
                    "enum": sorted(_ALLOWED_POLICIES),
                    "default": "rename",
                },
                "operations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["source", "destination"],
                        "properties": {
                            "source": {"type": "string"},
                            "destination": {"type": "string"},
                        },
                    },
                },
            },
        },
    )

    def resolve_target(self, parameters: dict[str, Any], _context: ToolContext) -> str:
        return str(parameters.get("directory") or self.definition.name)

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        directory = parameters.get("directory")
        if not isinstance(directory, str) or not directory.strip():
            raise DomainValidationError("'directory' must be a non-empty string.")
        collision_policy = str(parameters.get("collision_policy", "rename")).strip().lower()
        if collision_policy not in _ALLOWED_POLICIES:
            raise DomainValidationError(
                f"'collision_policy' must be one of {sorted(_ALLOWED_POLICIES)}."
            )

        ops_raw = parameters.get("operations")
        normalized_ops: list[dict[str, str]] | None = None
        if ops_raw is not None:
            if not isinstance(ops_raw, list) or len(ops_raw) > _MAX_BATCH_OPS:
                raise DomainValidationError(
                    f"'operations' must be a list of at most {_MAX_BATCH_OPS} entries."
                )
            normalized_ops = []
            for item in ops_raw:
                if not isinstance(item, dict):
                    raise DomainValidationError("Each operation entry must be an object.")
                src = item.get("source")
                dst = item.get("destination")
                if not isinstance(src, str) or not src.strip() or not isinstance(dst, str) or not dst.strip():
                    raise DomainValidationError(
                        "Each operation must include non-empty 'source' and 'destination' paths."
                    )
                normalized_ops.append({"source": src.strip(), "destination": dst.strip()})

        return {
            "directory": directory.strip(),
            "collision_policy": collision_policy,
            "operations": normalized_ops,
        }

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        base_dir = resolve_confined_path(
            parameters["directory"],
            context.allowed_roots,
            for_mutation=True,
        )
        if not base_dir.exists() or not base_dir.is_dir():
            raise NotFoundError("Directory", parameters["directory"])

        policy: str = parameters["collision_policy"]
        explicit_ops: list[dict[str, str]] | None = parameters.get("operations")

        planned: list[tuple[Path, Path, str]] = []
        planned_targets: set[str] = set()

        if explicit_ops is not None:
            for op in explicit_ops:
                src = resolve_confined_path(op["source"], context.allowed_roots, for_mutation=True)
                dst = resolve_confined_path(op["destination"], context.allowed_roots, for_mutation=True)
                if not src.exists() or not src.is_file():
                    raise NotFoundError("File", op["source"])
                cat = dst.parent.name
                planned.append((src, dst, cat))
        else:
            for entry in sorted(base_dir.iterdir(), key=lambda p: p.name.lower()):
                if not entry.is_file():
                    continue
                cat = classify_extension_category(entry.suffix.lower())
                dst_dir = base_dir / cat
                planned.append((entry, dst_dir / entry.name, cat))
                if len(planned) >= _MAX_BATCH_OPS:
                    break

        if context.dry_run:
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Dry-run validated {len(planned)} organization move(s).",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={"directory": str(base_dir), "planned_count": len(planned), "dry_run": True},
            )

        moved: list[dict[str, str]] = []
        skipped: list[dict[str, str]] = []

        for src, dst, cat in planned:
            if src.resolve() == dst.resolve():
                skipped.append({"source": str(src), "reason": "already_at_destination"})
                continue

            final_dst = dst
            if final_dst.exists() or str(final_dst).lower() in planned_targets:
                if policy == "fail":
                    raise WindowsAutomationError(
                        WindowsErrorCode.FILE_OPERATION_CONFLICT,
                        f"Destination '{final_dst.name}' already exists; silent overwrite is denied.",
                        details={"destination": str(final_dst)},
                    )
                if policy == "skip":
                    skipped.append({"source": str(src), "reason": "destination_exists"})
                    continue
                final_dst, _ = build_collision_safe_destination(
                    final_dst.parent,
                    final_dst.name,
                    planned_targets,
                )
            else:
                planned_targets.add(str(final_dst).lower())

            final_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(final_dst))
            try:
                shutil.copystat(final_dst, final_dst)
            except OSError:
                pass
            moved.append(
                {
                    "source": str(src),
                    "destination": str(final_dst),
                    "category": cat,
                }
            )

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Organized {len(moved)} file(s) ({len(skipped)} skipped) in '{base_dir.name}'.",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data={
                "directory": str(base_dir),
                "moved_count": len(moved),
                "skipped_count": len(skipped),
                "moved": moved,
                "skipped": skipped,
            },
        )
