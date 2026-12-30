"""Centralized policy evaluation engine enforcing safety boundaries."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.core.constants import PolicyDecision, RiskLevel, ToolCategory
from app.core.security import (
    has_unsafe_path_syntax,
    is_path_within_roots,
    is_protected_mutation_path,
    is_protected_path,
    resolve_candidate_path,
)
from app.security.risk_classifier import RiskAssessment
from app.tools.browser.browser_security import (
    BrowserSecurityService,
    is_sensitive_form_field,
)
from app.tools.browser.browser_storage import DANGEROUS_DOWNLOAD_EXTENSIONS
from app.tools.browser.exceptions import BrowserAutomationError
from app.tools.windows.process_inspector import is_protected_process

_FILESYSTEM_PATH_FIELDS: tuple[str, ...] = ("path", "source", "destination", "directory")


@dataclass(frozen=True, slots=True)
class PolicyEvaluation:
    """Result of policy evaluation for a requested tool action."""

    decision: PolicyDecision
    risk: RiskAssessment
    reason: str


def _is_mutating_field(tool_name: str, action: str, field: str) -> bool:
    if tool_name in {"file_writer", "filesystem_organizer"}:
        return field in {"path", "directory", "source", "destination"}
    if tool_name == "directory_manager":
        return field == "path" and action in {"create", "delete"}
    if tool_name == "file_manager":
        if field == "destination" and action in {"copy", "move"}:
            return True
        if field == "source" and action in {"move", "delete"}:
            return True
    return False


class PolicyEngine:
    """Evaluate tool enablement, filesystem confinement, browser SSRF, and approval policies."""

    def __init__(
        self,
        *,
        require_approval_for_high_risk: bool = True,
        allowed_local_hosts: tuple[str, ...] | list[str] = (),
        allow_visible_browser_mode: bool = False,
    ) -> None:
        self._require_approval_for_high_risk = require_approval_for_high_risk
        self._allowed_local_hosts = tuple(allowed_local_hosts)
        self._allow_visible_browser_mode = allow_visible_browser_mode
        self._browser_security = BrowserSecurityService(allowed_local_hosts=self._allowed_local_hosts)

    def _validate_path_value(
        self,
        *,
        tool_name: str,
        action: str,
        field: str,
        raw_value: object,
        allowed_roots: tuple[Path, ...],
        risk: RiskAssessment,
    ) -> PolicyEvaluation | None:
        if not raw_value:
            return None
        raw_str = str(raw_value)
        if has_unsafe_path_syntax(raw_str):
            return PolicyEvaluation(
                decision=PolicyDecision.DENY,
                risk=risk,
                reason=f"Unsafe path syntax for '{field}' is denied.",
            )
        base_anchor = allowed_roots[0] if allowed_roots else None
        resolved = resolve_candidate_path(raw_str, base_anchor)
        mutates = _is_mutating_field(tool_name, action, field)
        if is_protected_path(resolved) or (mutates and is_protected_mutation_path(resolved)):
            return PolicyEvaluation(
                decision=PolicyDecision.DENY,
                risk=risk,
                reason=f"Access to protected path '{resolved.name}' is denied.",
            )
        if not is_path_within_roots(resolved, allowed_roots):
            return PolicyEvaluation(
                decision=PolicyDecision.DENY,
                risk=risk,
                reason=f"Path for '{field}' escapes allowed workspace directories.",
            )
        return None

    def evaluate(
        self,
        *,
        tool_name: str,
        tool_enabled: bool,
        category: ToolCategory,
        risk: RiskAssessment,
        parameters: dict[str, Any],
        allowed_roots: tuple[Path, ...],
    ) -> PolicyEvaluation:
        if not tool_enabled:
            return PolicyEvaluation(
                decision=PolicyDecision.DENY,
                risk=risk,
                reason=f"Tool '{tool_name}' is disabled by configuration.",
            )

        action = str(parameters.get("action") or parameters.get("mode") or "").strip().lower()

        if category == ToolCategory.FILESYSTEM or (
            tool_name == "windows_apps" and action in {"open_folder", "open_document"}
        ):
            for field in _FILESYSTEM_PATH_FIELDS:
                denial = self._validate_path_value(
                    tool_name=tool_name,
                    action=action,
                    field=field,
                    raw_value=parameters.get(field),
                    allowed_roots=allowed_roots,
                    risk=risk,
                )
                if denial is not None:
                    return denial

            ops = parameters.get("operations")
            if isinstance(ops, list):
                for item in ops:
                    if not isinstance(item, dict):
                        continue
                    for field in ("source", "destination"):
                        denial = self._validate_path_value(
                            tool_name=tool_name,
                            action=action,
                            field=field,
                            raw_value=item.get(field),
                            allowed_roots=allowed_roots,
                            risk=risk,
                        )
                        if denial is not None:
                            return denial

        if tool_name == "windows_apps" and action == "open_url":
            raw_url = str(parameters.get("url") or "").strip()
            parsed = urlparse(raw_url)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                return PolicyEvaluation(
                    decision=PolicyDecision.DENY,
                    risk=risk,
                    reason="Only valid http:// or https:// URLs may be launched.",
                )

        if category == ToolCategory.BROWSER:
            if (
                tool_name == "browser_create_session"
                and parameters.get("headless") is False
                and not self._allow_visible_browser_mode
            ):
                return PolicyEvaluation(
                    decision=PolicyDecision.DENY,
                    risk=risk,
                    reason="Visible browser mode is disabled by application security settings.",
                )

            if tool_name == "browser_fill":
                loc = parameters.get("locator")
                if isinstance(loc, dict) and is_sensitive_form_field(
                    str(loc.get("value") or ""),
                    str(loc.get("name") or ""),
                ):
                    return PolicyEvaluation(
                        decision=PolicyDecision.DENY,
                        risk=risk,
                        reason="Automatically entering passwords, OTPs, or payment details is denied.",
                    )

            if tool_name in {"browser_navigate", "browser_create_page", "browser_download"}:
                raw_url = parameters.get("url")
                if isinstance(raw_url, str) and raw_url.strip():
                    try:
                        self._browser_security.validate_navigation_url(raw_url, resolve_dns=False)
                    except BrowserAutomationError as exc:
                        return PolicyEvaluation(
                            decision=PolicyDecision.DENY,
                            risk=risk,
                            reason=exc.message,
                        )
                    if tool_name == "browser_download":
                        parsed_dl = urlparse(raw_url.strip())
                        suffix = Path(parsed_dl.path).suffix.lower()
                        if suffix in DANGEROUS_DOWNLOAD_EXTENSIONS:
                            return PolicyEvaluation(
                                decision=PolicyDecision.DENY,
                                risk=risk,
                                reason=f"Downloading executable or script extension '{suffix}' is blocked.",
                            )

        if tool_name == "process_manager" and action == "terminate":
            raw_pid = parameters.get("pid")
            try:
                pid = int(raw_pid) if raw_pid is not None else -1
            except (TypeError, ValueError):
                pid = -1
            protected, reason = is_protected_process(pid, None)
            if protected:
                return PolicyEvaluation(
                    decision=PolicyDecision.DENY,
                    risk=risk,
                    reason=reason or "Terminating system or current backend process is denied.",
                )

        if category == ToolCategory.INTEGRATION and tool_name == "github_delete_repository":
            return PolicyEvaluation(
                decision=PolicyDecision.DENY,
                risk=risk,
                reason="Deleting GitHub repositories is strictly prohibited by security policy.",
            )

        if tool_name in {
            "github_create_issue",
            "github_update_issue",
            "github_add_issue_comment",
            "github_create_pr_review",
        } and self._require_approval_for_high_risk:
            reason = risk.reasons[0] if risk.reasons else "GitHub mutation requires user confirmation."
            return PolicyEvaluation(
                decision=PolicyDecision.REQUIRE_APPROVAL,
                risk=risk,
                reason=reason,
            )

        if (
            risk.level in {RiskLevel.HIGH, RiskLevel.CRITICAL}
            and self._require_approval_for_high_risk
        ):
            reason = risk.reasons[0] if risk.reasons else "High-risk operation requires approval."
            return PolicyEvaluation(
                decision=PolicyDecision.REQUIRE_APPROVAL,
                risk=risk,
                reason=reason,
            )

        return PolicyEvaluation(
            decision=PolicyDecision.ALLOW,
            risk=risk,
            reason="Operation satisfies security policy.",
        )
