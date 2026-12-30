"""Deterministic risk classification for tool operations and actions."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.core.security import is_protected_path, resolve_candidate_path

_FILESYSTEM_PATH_FIELDS: tuple[str, ...] = ("path", "source", "destination", "directory")


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    """Computed risk level and human-readable reasons for an operation."""

    level: RiskLevel
    reasons: list[str] = field(default_factory=list)


class RiskClassifier:
    """Classify tool actions into LOW, MEDIUM, HIGH, or CRITICAL risk levels."""

    def classify(
        self,
        *,
        tool_name: str,
        category: ToolCategory,
        default_risk: RiskLevel,
        parameters: dict[str, Any],
        allowed_roots: tuple[Path, ...] = (),
    ) -> RiskAssessment:
        reasons: list[str] = []
        base_anchor = allowed_roots[0] if allowed_roots else None

        if category == ToolCategory.FILESYSTEM or (
            tool_name == "windows_apps" and parameters.get("path")
        ):
            for key in _FILESYSTEM_PATH_FIELDS:
                raw_value = parameters.get(key)
                if raw_value:
                    resolved = resolve_candidate_path(str(raw_value), base_anchor)
                    if is_protected_path(resolved):
                        return RiskAssessment(
                            level=RiskLevel.CRITICAL,
                            reasons=[f"Target '{key}' touches a protected system or secret path."],
                        )
            ops = parameters.get("operations")
            if isinstance(ops, list):
                for item in ops:
                    if not isinstance(item, dict):
                        continue
                    for key in ("source", "destination"):
                        raw_op_path = item.get(key)
                        if raw_op_path:
                            resolved_op = resolve_candidate_path(str(raw_op_path), base_anchor)
                            if is_protected_path(resolved_op):
                                return RiskAssessment(
                                    level=RiskLevel.CRITICAL,
                                    reasons=[f"Operation '{key}' touches a protected system or secret path."],
                                )

        action = str(parameters.get("action") or parameters.get("mode") or "").strip().lower()

        if tool_name == "file_writer":
            if action == "overwrite":
                return RiskAssessment(
                    level=RiskLevel.HIGH,
                    reasons=["Overwriting an existing file can destroy previous contents."],
                )
            return RiskAssessment(
                level=RiskLevel.MEDIUM,
                reasons=["Writing or appending files mutates workspace storage."],
            )

        if tool_name == "file_manager":
            if action in {"delete", "move", "copy"}:
                return RiskAssessment(
                    level=RiskLevel.HIGH,
                    reasons=[f"Filesystem '{action}' modifies or removes stored files."],
                )
            return RiskAssessment(level=RiskLevel.LOW, reasons=["Read-only file inspection."])

        if tool_name == "directory_manager":
            if action == "delete":
                return RiskAssessment(
                    level=RiskLevel.HIGH,
                    reasons=["Deleting a directory removes filesystem structure."],
                )
            if action == "create":
                return RiskAssessment(
                    level=RiskLevel.MEDIUM,
                    reasons=["Creating a directory modifies workspace storage."],
                )
            return RiskAssessment(level=RiskLevel.LOW, reasons=["Read-only directory listing."])

        if tool_name == "filesystem_inspector":
            return RiskAssessment(
                level=RiskLevel.LOW,
                reasons=["Read-only filesystem inspection or non-mutating organization plan."],
            )

        if tool_name == "filesystem_organizer":
            return RiskAssessment(
                level=RiskLevel.HIGH,
                reasons=["Batch organizing files moves items between workspace directories."],
            )

        if tool_name == "windows_apps":
            if action in {"discover", "list", "is_running"}:
                return RiskAssessment(
                    level=RiskLevel.LOW,
                    reasons=["Read-only Windows application catalog or process check."],
                )
            return RiskAssessment(
                level=RiskLevel.MEDIUM,
                reasons=[f"Opening registered desktop target ('{action}')."],
            )

        if tool_name == "windows_windows":
            if action in {"list", "foreground"}:
                return RiskAssessment(
                    level=RiskLevel.LOW,
                    reasons=["Read-only desktop window enumeration."],
                )
            if action == "close":
                return RiskAssessment(
                    level=RiskLevel.HIGH,
                    reasons=["Closing an application window may discard unsaved user work."],
                )
            return RiskAssessment(
                level=RiskLevel.MEDIUM,
                reasons=[f"Desktop window state update ('{action}')."],
            )

        if tool_name == "windows_input":
            return RiskAssessment(
                level=RiskLevel.HIGH,
                reasons=[f"Desktop input injection ('{action}') requires explicit approval."],
            )

        if tool_name == "process_manager":
            if action == "terminate":
                return RiskAssessment(
                    level=RiskLevel.CRITICAL,
                    reasons=["Terminating an OS process can interrupt active workloads."],
                )
            return RiskAssessment(
                level=RiskLevel.LOW,
                reasons=["Read-only process listing or inspection."],
            )

        reasons.append(f"Default risk classification for '{tool_name}'.")
        return RiskAssessment(level=default_risk, reasons=reasons)
