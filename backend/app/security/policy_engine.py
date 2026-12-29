"""Centralized policy evaluation engine enforcing safety boundaries."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.constants import PolicyDecision, RiskLevel, ToolCategory
from app.core.security import (
    has_unsafe_path_syntax,
    is_path_within_roots,
    is_protected_mutation_path,
    is_protected_path,
    resolve_candidate_path,
)
from app.security.risk_classifier import RiskAssessment

_FILESYSTEM_PATH_FIELDS: tuple[str, ...] = ("path", "source", "destination", "directory")


@dataclass(frozen=True, slots=True)
class PolicyEvaluation:
    """Result of policy evaluation for a requested tool action."""

    decision: PolicyDecision
    risk: RiskAssessment
    reason: str


def _is_mutating_field(tool_name: str, action: str, field: str) -> bool:
    if tool_name == "file_writer":
        return field == "path"
    if tool_name == "directory_manager":
        return field == "path" and action in {"create", "delete"}
    if tool_name == "file_manager":
        if field == "destination" and action in {"copy", "move"}:
            return True
        if field == "source" and action in {"move", "delete"}:
            return True
    return False


class PolicyEngine:
    """Evaluate tool enablement, filesystem confinement, and approval policies."""

    def __init__(self, *, require_approval_for_high_risk: bool = True) -> None:
        self._require_approval_for_high_risk = require_approval_for_high_risk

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

        if category == ToolCategory.FILESYSTEM:
            base_anchor = allowed_roots[0] if allowed_roots else None
            for field in _FILESYSTEM_PATH_FIELDS:
                raw_value = parameters.get(field)
                if not raw_value:
                    continue
                raw_str = str(raw_value)
                if has_unsafe_path_syntax(raw_str):
                    return PolicyEvaluation(
                        decision=PolicyDecision.DENY,
                        risk=risk,
                        reason=f"Unsafe path syntax for '{field}' is denied.",
                    )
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

        if tool_name == "process_manager" and action == "terminate":
            raw_pid = parameters.get("pid")
            try:
                pid = int(raw_pid) if raw_pid is not None else -1
            except (TypeError, ValueError):
                pid = -1
            if pid <= 4 or pid == os.getpid():
                return PolicyEvaluation(
                    decision=PolicyDecision.DENY,
                    risk=risk,
                    reason="Terminating system or current backend process is denied.",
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
