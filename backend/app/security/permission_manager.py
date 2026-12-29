"""Central permission gate combining risk classification, policy rules, and approvals."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.constants import PolicyDecision, RiskLevel, ToolCategory
from app.models.approval import Approval
from app.security.approval_manager import ApprovalManager
from app.security.policy_engine import PolicyEngine, PolicyEvaluation
from app.security.risk_classifier import RiskClassifier


@dataclass(frozen=True, slots=True)
class PermissionCheckResult:
    """Outcome of centralized permission enforcement."""

    allowed: bool
    requires_approval: bool
    evaluation: PolicyEvaluation
    verified_approval: Approval | None = None


class PermissionManager:
    """Coordinate RiskClassifier, PolicyEngine, and ApprovalManager."""

    def __init__(
        self,
        *,
        risk_classifier: RiskClassifier | None = None,
        policy_engine: PolicyEngine | None = None,
        approval_manager: ApprovalManager | None = None,
    ) -> None:
        self._risk_classifier = risk_classifier or RiskClassifier()
        self._policy_engine = policy_engine or PolicyEngine()
        self._approval_manager = approval_manager or ApprovalManager()

    def check_tool_execution(
        self,
        *,
        db: Session | None,
        tool_name: str,
        tool_enabled: bool,
        category: ToolCategory,
        default_risk: RiskLevel,
        parameters: dict[str, Any],
        target: str,
        allowed_roots: tuple[Path, ...],
        approval_id: UUID | None = None,
    ) -> PermissionCheckResult:
        assessment = self._risk_classifier.classify(
            tool_name=tool_name,
            category=category,
            default_risk=default_risk,
            parameters=parameters,
            allowed_roots=allowed_roots,
        )
        evaluation = self._policy_engine.evaluate(
            tool_name=tool_name,
            tool_enabled=tool_enabled,
            category=category,
            risk=assessment,
            parameters=parameters,
            allowed_roots=allowed_roots,
        )

        if evaluation.decision == PolicyDecision.DENY:
            return PermissionCheckResult(
                allowed=False,
                requires_approval=False,
                evaluation=evaluation,
            )

        if evaluation.decision == PolicyDecision.REQUIRE_APPROVAL:
            if approval_id is not None and db is not None:
                verified = self._approval_manager.verify_approved_for_execution(
                    db,
                    approval_id,
                    action_type=tool_name,
                    target=target,
                    parameters_snapshot=parameters,
                )
                return PermissionCheckResult(
                    allowed=True,
                    requires_approval=False,
                    evaluation=evaluation,
                    verified_approval=verified,
                )
            return PermissionCheckResult(
                allowed=False,
                requires_approval=True,
                evaluation=evaluation,
            )

        return PermissionCheckResult(
            allowed=True,
            requires_approval=False,
            evaluation=evaluation,
        )
