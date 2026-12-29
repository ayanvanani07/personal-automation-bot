"""Central permission gate enforcing sealed authorization tokens for execution."""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.constants import PolicyDecision, RiskLevel, ToolCategory
from app.models.approval import Approval
from app.security.approval_manager import ApprovalManager
from app.security.policy_engine import PolicyEngine, PolicyEvaluation
from app.security.risk_classifier import RiskClassifier
from app.utils.datetime_utils import utc_now

_AUTH_SEAL = object()


@dataclass(frozen=True, slots=True)
class ExecutionAuthorization:
    """Sealed authorization artifact issued only by PermissionManager."""

    tool_name: str
    category: ToolCategory
    risk_level: RiskLevel
    policy_decision: PolicyDecision
    target: str
    parameters: dict[str, Any]
    allowed_roots: tuple[Path, ...]
    dry_run: bool
    approval_id: UUID | None
    authorized_at: datetime
    _seal: object = field(repr=False)


def is_valid_execution_authorization(authorization: Any) -> bool:
    """Verify an ExecutionAuthorization was issued by PermissionManager."""
    return isinstance(authorization, ExecutionAuthorization) and authorization._seal is _AUTH_SEAL


@dataclass(frozen=True, slots=True)
class PermissionCheckResult:
    """Outcome of centralized permission enforcement."""

    allowed: bool
    requires_approval: bool
    evaluation: PolicyEvaluation
    verified_approval: Approval | None = None
    authorization: ExecutionAuthorization | None = None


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
        dry_run: bool = False,
        consume_approval: bool = False,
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

        verified_approval: Approval | None = None
        if evaluation.decision == PolicyDecision.REQUIRE_APPROVAL:
            if approval_id is None or db is None:
                return PermissionCheckResult(
                    allowed=False,
                    requires_approval=True,
                    evaluation=evaluation,
                )
            if consume_approval and not dry_run:
                verified_approval = self._approval_manager.consume_approved_for_execution(
                    db,
                    approval_id,
                    action_type=tool_name,
                    target=target,
                    parameters_snapshot=parameters,
                )
            else:
                verified_approval = self._approval_manager.verify_approved_for_execution(
                    db,
                    approval_id,
                    action_type=tool_name,
                    target=target,
                    parameters_snapshot=parameters,
                )

        authorization = ExecutionAuthorization(
            tool_name=tool_name,
            category=category,
            risk_level=evaluation.risk.level,
            policy_decision=evaluation.decision,
            target=target,
            parameters=dict(parameters),
            allowed_roots=allowed_roots,
            dry_run=dry_run,
            approval_id=approval_id,
            authorized_at=utc_now(),
            _seal=_AUTH_SEAL,
        )
        return PermissionCheckResult(
            allowed=True,
            requires_approval=False,
            evaluation=evaluation,
            verified_approval=verified_approval,
            authorization=authorization,
        )

    def authorize_tool_execution(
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
        dry_run: bool = False,
    ) -> PermissionCheckResult:
        """Authorize tool execution and atomically consume high-risk approvals once."""
        return self.check_tool_execution(
            db=db,
            tool_name=tool_name,
            tool_enabled=tool_enabled,
            category=category,
            default_risk=default_risk,
            parameters=parameters,
            target=target,
            allowed_roots=allowed_roots,
            approval_id=approval_id,
            dry_run=dry_run,
            consume_approval=True,
        )
