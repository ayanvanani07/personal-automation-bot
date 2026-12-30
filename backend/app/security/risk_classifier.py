"""Deterministic risk classification for tool operations and actions."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.constants import RiskLevel, ToolCategory
from app.core.security import is_protected_path, resolve_candidate_path
from app.tools.browser.browser_security import (
    is_sensitive_action_target,
    is_sensitive_form_field,
)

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

        if tool_name == "browser_download":
            return RiskAssessment(
                level=RiskLevel.HIGH,
                reasons=["Downloading external files via Playwright requires explicit user approval."],
            )

        if tool_name == "browser_click":
            loc = parameters.get("locator")
            loc_value = str(loc.get("value") or "") if isinstance(loc, dict) else ""
            loc_name = str(loc.get("name") or "") if isinstance(loc, dict) else ""
            explicit_submit = bool(parameters.get("submit", False))
            if is_sensitive_action_target(loc_value, loc_name, explicit_submit=explicit_submit):
                return RiskAssessment(
                    level=RiskLevel.HIGH,
                    reasons=["Form submission or state-changing web click requires explicit approval."],
                )
            return RiskAssessment(
                level=RiskLevel.MEDIUM,
                reasons=["Controlled click interaction on an active webpage."],
            )

        if tool_name == "browser_press_key":
            loc = parameters.get("locator")
            loc_value = str(loc.get("value") or "") if isinstance(loc, dict) else ""
            loc_name = str(loc.get("name") or "") if isinstance(loc, dict) else ""
            explicit_submit = bool(parameters.get("submit", False))
            if explicit_submit or (
                isinstance(loc, dict) and is_sensitive_action_target(loc_value, loc_name)
            ):
                return RiskAssessment(
                    level=RiskLevel.HIGH,
                    reasons=["Submitting or triggering a sensitive key action requires explicit approval."],
                )
            return RiskAssessment(
                level=RiskLevel.MEDIUM,
                reasons=["Controlled key press on an active webpage."],
            )

        if tool_name == "browser_fill":
            loc = parameters.get("locator")
            loc_value = str(loc.get("value") or "") if isinstance(loc, dict) else ""
            loc_name = str(loc.get("name") or "") if isinstance(loc, dict) else ""
            if is_sensitive_form_field(loc_value, loc_name):
                return RiskAssessment(
                    level=RiskLevel.CRITICAL,
                    reasons=["Targeting password, OTP, or payment credential inputs is restricted."],
                )
            return RiskAssessment(
                level=RiskLevel.MEDIUM,
                reasons=["Controlled non-sensitive form field fill."],
            )

        if tool_name == "github_merge_pull_request":
            return RiskAssessment(
                level=RiskLevel.CRITICAL,
                reasons=["Merging a GitHub pull request mutates target branch history permanently."],
            )

        if tool_name in {
            "gmail_send_message",
            "gmail_trash_message",
            "calendar_create_event",
            "calendar_update_event",
            "calendar_delete_event",
        }:
            return RiskAssessment(
                level=RiskLevel.HIGH,
                reasons=[f"External mutation tool '{tool_name}' requires explicit user approval."],
            )

        if tool_name in {
            "gmail_create_draft",
            "gmail_mark_read",
            "gmail_archive_message",
            "gmail_add_label",
            "github_create_issue",
            "github_update_issue",
            "github_add_issue_comment",
            "github_create_pr_review",
        }:
            return RiskAssessment(
                level=RiskLevel.MEDIUM,
                reasons=[f"External service modification '{tool_name}' classified as MEDIUM risk."],
            )

        if category == ToolCategory.INTEGRATION:
            return RiskAssessment(
                level=RiskLevel.LOW,
                reasons=[f"Read-only external integration query ('{tool_name}')."],
            )

        reasons.append(f"Default risk classification for '{tool_name}'.")
        return RiskAssessment(level=default_risk, reasons=reasons)
