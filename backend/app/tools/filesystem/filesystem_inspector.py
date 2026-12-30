"""Read-only filesystem intelligence, disk usage, duplicate detection, and organization planning."""

import hashlib
import mimetypes
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil

from app.core.constants import RiskLevel, ToolCategory, WindowsErrorCode
from app.core.exceptions import DomainValidationError, NotFoundError
from app.core.security import is_protected_path
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.filesystem import resolve_confined_path
from app.tools.windows.exceptions import WindowsAutomationError

_ALLOWED_ACTIONS = {"metadata", "stats", "disk_usage", "duplicates", "organize_plan"}
_MAX_SCAN_ENTRIES = 500
_MAX_HASH_BYTES = 16 * 1024 * 1024

_CATEGORY_EXTENSION_MAP: dict[str, str] = {
    ".pdf": "Documents",
    ".doc": "Documents",
    ".docx": "Documents",
    ".txt": "Documents",
    ".md": "Documents",
    ".rtf": "Documents",
    ".xls": "Spreadsheets",
    ".xlsx": "Spreadsheets",
    ".csv": "Spreadsheets",
    ".ods": "Spreadsheets",
    ".ppt": "Presentations",
    ".pptx": "Presentations",
    ".png": "Images",
    ".jpg": "Images",
    ".jpeg": "Images",
    ".gif": "Images",
    ".webp": "Images",
    ".svg": "Images",
    ".bmp": "Images",
    ".zip": "Archives",
    ".7z": "Archives",
    ".rar": "Archives",
    ".tar": "Archives",
    ".gz": "Archives",
    ".py": "Code",
    ".ts": "Code",
    ".tsx": "Code",
    ".js": "Code",
    ".json": "Code",
    ".yaml": "Code",
    ".yml": "Code",
    ".sql": "Code",
    ".mp3": "Media",
    ".wav": "Media",
    ".mp4": "Media",
    ".mkv": "Media",
    ".mov": "Media",
}


def classify_extension_category(suffix: str) -> str:
    """Deterministically map a lowercase file extension to an organization folder category."""
    return _CATEGORY_EXTENSION_MAP.get(suffix.strip().lower(), "Other")


def build_collision_safe_destination(
    target_dir: Path,
    filename: str,
    planned_targets: set[str],
) -> tuple[Path, bool]:
    """Generate a unique non-overwriting destination path inside target_dir."""
    candidate = target_dir / filename
    if str(candidate).lower() not in planned_targets and not candidate.exists():
        planned_targets.add(str(candidate).lower())
        return candidate, False

    stem = Path(filename).stem
    suffix = Path(filename).suffix
    for counter in range(1, 500):
        alt = target_dir / f"{stem} ({counter}){suffix}"
        if str(alt).lower() not in planned_targets and not alt.exists():
            planned_targets.add(str(alt).lower())
            return alt, True

    raise WindowsAutomationError(
        WindowsErrorCode.FILE_OPERATION_CONFLICT,
        f"Exhausted collision-safe filenames for '{filename}'.",
    )


def _sha256_streaming(file_path: Path) -> str | None:
    try:
        if file_path.stat().st_size > _MAX_HASH_BYTES:
            return None
        digest = hashlib.sha256()
        with file_path.open("rb") as handle:
            while chunk := handle.read(65_536):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


class FilesystemInspectorTool(ToolInterface):
    """Inspect metadata, stats, disk usage, duplicates, and read-only file organization plans."""

    definition = ToolDefinition(
        name="filesystem_inspector",
        description="Inspect file metadata, directory statistics, disk usage, duplicate candidates, and deterministic organization plans inside confined workspace roots.",
        category=ToolCategory.FILESYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        timeout_seconds=30.0,
        parameters_schema={
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {
                    "type": "string",
                    "enum": sorted(_ALLOWED_ACTIONS),
                    "default": "stats",
                },
                "path": {"type": "string", "default": "."},
                "max_entries": {"type": "integer", "default": 100},
            },
        },
    )

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        action = str(parameters.get("action", "stats")).strip().lower()
        if action not in _ALLOWED_ACTIONS:
            raise DomainValidationError(f"'action' must be one of {sorted(_ALLOWED_ACTIONS)}.")
        raw_path = str(parameters.get("path", ".")).strip() or "."
        max_entries = parameters.get("max_entries", 100)
        if not isinstance(max_entries, int) or not 1 <= max_entries <= _MAX_SCAN_ENTRIES:
            raise DomainValidationError(
                f"'max_entries' must be an integer between 1 and {_MAX_SCAN_ENTRIES}."
            )
        return {"action": action, "path": raw_path, "max_entries": max_entries}

    def execute(self, parameters: dict[str, Any], context: ToolContext) -> ToolResult:
        started = time.perf_counter()
        action: str = parameters["action"]
        target = resolve_confined_path(parameters["path"], context.allowed_roots, for_mutation=False)

        if not target.exists():
            raise NotFoundError("Path", parameters["path"])

        if action == "metadata":
            stat = target.stat()
            mime_type, _ = mimetypes.guess_type(target.name)
            suffix = target.suffix.lower() if target.is_file() else ""
            is_readonly = not os.access(target, os.W_OK)
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Inspected metadata for '{target.name}'.",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                data={
                    "path": str(target),
                    "name": target.name,
                    "type": "directory" if target.is_dir() else "file",
                    "extension": suffix or None,
                    "mime_type": mime_type or ("inode/directory" if target.is_dir() else "application/octet-stream"),
                    "category": "Directory" if target.is_dir() else classify_extension_category(suffix),
                    "size_bytes": stat.st_size if target.is_file() else 0,
                    "is_readonly": is_readonly,
                    "created_at_utc": datetime.fromtimestamp(stat.st_ctime, tz=UTC).isoformat(),
                    "modified_at_utc": datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
                },
            )

        if not target.is_dir():
            raise WindowsAutomationError(
                WindowsErrorCode.DIRECTORY_NOT_FOUND,
                f"Target '{parameters['path']}' must be an existing directory for '{action}'.",
            )

        if action == "organize_plan":
            return self._build_organize_plan(target, started, max_entries=parameters["max_entries"])

        file_count = 0
        dir_count = 0
        empty_dirs: list[str] = []
        total_bytes = 0
        categories: dict[str, int] = {}
        extensions: dict[str, int] = {}
        files_seen: list[tuple[Path, int]] = []

        for root_str, dirnames, filenames in os.walk(target):
            root_path = Path(root_str)
            # Prune protected subtrees cleanly before descending
            safe_dirs = []
            for dname in sorted(dirnames):
                child_dir = root_path / dname
                if is_protected_path(child_dir):
                    continue
                safe_dirs.append(dname)
                dir_count += 1
                try:
                    if not any(child_dir.iterdir()) and len(empty_dirs) < 50:
                        empty_dirs.append(str(child_dir))
                except OSError:
                    pass
            dirnames[:] = safe_dirs

            for fname in sorted(filenames):
                fpath = root_path / fname
                if is_protected_path(fpath):
                    continue
                try:
                    size = fpath.stat().st_size
                except OSError:
                    continue
                file_count += 1
                total_bytes += size
                ext = fpath.suffix.lower() or "(none)"
                extensions[ext] = extensions.get(ext, 0) + 1
                cat = classify_extension_category(fpath.suffix.lower())
                categories[cat] = categories.get(cat, 0) + 1
                files_seen.append((fpath, size))
                if len(files_seen) >= _MAX_SCAN_ENTRIES:
                    break
            if len(files_seen) >= _MAX_SCAN_ENTRIES:
                break

        elapsed = round((time.perf_counter() - started) * 1000, 2)
        if action == "stats":
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Scanned {file_count} file(s) and {dir_count} folder(s) in '{target.name}'.",
                duration_ms=elapsed,
                data={
                    "directory": str(target),
                    "file_count": file_count,
                    "directory_count": dir_count,
                    "empty_directory_count": len(empty_dirs),
                    "empty_directories": empty_dirs,
                    "total_bytes": total_bytes,
                    "categories": dict(sorted(categories.items())),
                    "extensions": dict(sorted(extensions.items())),
                    "sample_entries": [
                        {"path": str(p), "name": p.name, "size_bytes": sz}
                        for p, sz in files_seen[:20]
                    ],
                },
            )

        if action == "disk_usage":
            usage = psutil.disk_usage(str(target))
            largest = sorted(files_seen, key=lambda pair: pair[1], reverse=True)[:15]
            return ToolResult(
                success=True,
                tool_name=self.definition.name,
                message=f"Computed disk usage for '{target.name}' ({total_bytes} scanned bytes).",
                duration_ms=elapsed,
                data={
                    "directory": str(target),
                    "scanned_files": file_count,
                    "scanned_bytes": total_bytes,
                    "disk_total_gb": round(usage.total / (1024 * 1024 * 1024), 2),
                    "disk_free_gb": round(usage.free / (1024 * 1024 * 1024), 2),
                    "disk_percent": round(usage.percent, 1),
                    "largest_files": [
                        {"path": str(p), "name": p.name, "size_bytes": sz}
                        for p, sz in largest
                    ],
                },
            )

        # Duplicates: bucket by exact byte size, then SHA-256
        by_size: dict[int, list[Path]] = {}
        for fpath, sz in files_seen:
            if sz > 0:
                by_size.setdefault(sz, []).append(fpath)

        duplicate_groups: list[dict[str, Any]] = []
        for sz, paths in by_size.items():
            if len(paths) < 2:
                continue
            by_hash: dict[str, list[str]] = {}
            for p in paths:
                digest = _sha256_streaming(p)
                if digest is not None:
                    by_hash.setdefault(digest, []).append(str(p))
            for digest, dup_paths in by_hash.items():
                if len(dup_paths) >= 2:
                    duplicate_groups.append(
                        {
                            "sha256": digest,
                            "size_bytes": sz,
                            "count": len(dup_paths),
                            "paths": sorted(dup_paths),
                        }
                    )

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Detected {len(duplicate_groups)} duplicate file group(s).",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data={
                "directory": str(target),
                "scanned_files": file_count,
                "duplicate_group_count": len(duplicate_groups),
                "duplicate_groups": duplicate_groups,
            },
        )

    def _build_organize_plan(
        self,
        target: Path,
        started: float,
        *,
        max_entries: int,
    ) -> ToolResult:
        planned_targets: set[str] = set()
        proposed_moves: list[dict[str, Any]] = []
        categories: dict[str, int] = {}

        for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_file() or is_protected_path(entry):
                continue
            category = classify_extension_category(entry.suffix.lower())
            categories[category] = categories.get(category, 0) + 1
            dest_dir = target / category
            dest_path, collision_renamed = build_collision_safe_destination(
                dest_dir,
                entry.name,
                planned_targets,
            )
            proposed_moves.append(
                {
                    "source": str(entry),
                    "destination": str(dest_path),
                    "filename": entry.name,
                    "category": category,
                    "size_bytes": entry.stat().st_size,
                    "collision_safe_renamed": collision_renamed,
                }
            )
            if len(proposed_moves) >= max_entries:
                break

        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message=f"Proposed organization plan for {len(proposed_moves)} file(s) in '{target.name}' (read-only).",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            data={
                "directory": str(target),
                "proposed_count": len(proposed_moves),
                "categories": categories,
                "proposed_moves": proposed_moves,
            },
        )
