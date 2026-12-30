"""Validation of schedule sources (AIPlan/Workflow), parameters, and approval posture."""

from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.ai.orchestration.plan_validator import PlanValidator
from app.ai.orchestration.schemas import AIPlanProposal, PlanStepProposal
from app.automation.execution_validator import is_step_destructive
from app.core.constants import (
    AIPlanStatus,
    DSTResolutionPolicy,
    PlanComplexity,
    PolicyDecision,
    RiskLevel,
    SchedulerErrorCode,
    TriggerType,
)
from app.core.security import sanitize_payload_for_audit
from app.models.ai_plan import AIPlan
from app.models.workflow import Workflow
from app.scheduling.exceptions import SchedulerError
from app.scheduling.trigger_manager import TriggerManager
from app.security.permission_manager import PermissionManager
from app.services.orchestration_ports import (
    PermissionSecurityEvaluator,
    RegistryToolCatalogAdapter,
)
from app.tools.registry import ToolRegistry


class ScheduleValidator:
    """Validate linked AIPlan/Workflow definitions and compute live risk/approval metadata."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        permission_manager: PermissionManager,
        allowed_roots: tuple[Path, ...],
        trigger_manager: TriggerManager,
    ) -> None:
        self._registry = tool_registry
        self._permissions = permission_manager
        self._allowed_roots = allowed_roots
        self._triggers = trigger_manager
        self._plan_validator = PlanValidator(
            tool_catalog=RegistryToolCatalogAdapter(tool_registry),
            security_evaluator=PermissionSecurityEvaluator(permission_manager),
            allowed_roots=allowed_roots,
        )

    def build_and_validate_snapshot_from_plan(
        self,
        db: Session,
        plan_id: UUID,
    ) -> tuple[dict[str, Any], bool, bool]:
        """Validate persisted AIPlan eligibility and return (sanitized_snapshot, has_approval, is_destructive)."""
        plan = db.scalar(
            select(AIPlan).options(selectinload(AIPlan.steps)).where(AIPlan.id == plan_id)
        )
        if plan is None:
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                f"Source AIPlan '{plan_id}' was not found.",
                details={"plan_id": str(plan_id)},
            )
        if plan.status in {
            AIPlanStatus.BLOCKED.value,
            AIPlanStatus.VALIDATION_FAILED.value,
            AIPlanStatus.CANCELLED.value,
        } or not plan.is_validated:
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                f"AIPlan '{plan_id}' with status '{plan.status}' is not validated for scheduling.",
                details={"plan_id": str(plan_id), "status": plan.status},
            )
        if not plan.steps:
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                f"AIPlan '{plan_id}' has zero executable steps.",
            )

        proposal = AIPlanProposal(
            summary=plan.summary,
            requires_clarification=False,
            clarification_question=None,
            collected_parameters=dict(plan.collected_parameters or {}),
            missing_parameters=[],
            estimated_complexity=PlanComplexity(plan.estimated_complexity),
            user_explanation=plan.user_explanation,
            steps=[
                PlanStepProposal(
                    step_id=step.step_id,
                    tool_name=step.tool_name,
                    description=step.description,
                    parameters=dict(step.parameters or {}),
                    depends_on=list(step.depends_on or []),
                )
                for step in plan.steps
            ],
        )
        return self._validate_proposal_snapshot(
            db,
            proposal=proposal,
            intent=plan.intent,
            confidence=plan.confidence,
            user_request=plan.user_request,
            conversation_id=plan.conversation_id,
            provider_id=plan.provider_id,
            model_id=plan.model_id,
        )

    def build_and_validate_snapshot_from_workflow(
        self,
        db: Session,
        workflow_id: UUID,
    ) -> tuple[dict[str, Any], bool, bool]:
        """Validate stored Workflow steps through PlanValidator cleanly."""
        wf = db.get(Workflow, workflow_id)
        if wf is None or not wf.enabled:
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                f"Workflow '{workflow_id}' was not found or is disabled.",
            )
        raw_steps = list((wf.definition or {}).get("steps") or [])
        if not raw_steps:
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                f"Workflow '{workflow_id}' defines no executable steps.",
            )
        proposal = AIPlanProposal(
            summary=wf.name[:500],
            requires_clarification=False,
            clarification_question=None,
            estimated_complexity=PlanComplexity.LOW,
            user_explanation=wf.description or f"Scheduled workflow '{wf.name}'.",
            steps=[PlanStepProposal.model_validate(item) for item in raw_steps],
        )
        return self._validate_proposal_snapshot(
            db,
            proposal=proposal,
            intent="WORKFLOW_REQUEST",
            confidence=1.0,
            user_request=wf.description or wf.name,
            conversation_id=None,
            provider_id=None,
            model_id=None,
        )

    def validate_snapshot_live(
        self,
        db: Session,
        snapshot: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], bool, bool]:
        """Revalidate persisted snapshot against current tool states and security policy before execution."""
        raw_steps = list(snapshot.get("steps") or [])
        proposal = AIPlanProposal(
            summary=str(snapshot.get("summary") or "Scheduled Automation")[:500],
            requires_clarification=False,
            clarification_question=None,
            estimated_complexity=PlanComplexity(
                str(snapshot.get("estimated_complexity") or PlanComplexity.LOW.value)
            ),
            user_explanation=str(snapshot.get("user_explanation") or "Scheduled automation run."),
            steps=[PlanStepProposal.model_validate(s) for s in raw_steps],
        )
        try:
            outcome = self._plan_validator.validate(db, proposal)
        except Exception as exc:
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                f"Scheduled plan failed revalidation: {exc}",
            ) from exc

        if outcome.has_blocked_steps or not outcome.is_validated:
            reasons = "; ".join(outcome.errors) if outcome.errors else "Plan blocked by policy."
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                reasons,
            )

        destructive = any(
            is_step_destructive(
                s.tool_name,
                s.parameters,
                risk_level=RiskLevel(s.risk_level),
            )
            or s.requires_approval
            for s in outcome.steps
        )
        validated_dicts = [s.model_dump(mode="json") for s in outcome.steps]
        return validated_dicts, outcome.has_approval_required_steps, destructive

    def _validate_proposal_snapshot(
        self,
        db: Session,
        *,
        proposal: AIPlanProposal,
        intent: str,
        confidence: float,
        user_request: str,
        conversation_id: UUID | None,
        provider_id: str | None,
        model_id: str | None,
    ) -> tuple[dict[str, Any], bool, bool]:
        try:
            outcome = self._plan_validator.validate(db, proposal)
        except Exception as exc:
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                f"Automation plan cannot be scheduled: {exc}",
            ) from exc

        if outcome.has_blocked_steps or not outcome.is_validated:
            reasons = "; ".join(outcome.errors) if outcome.errors else "Plan contains blocked steps."
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                reasons,
            )

        destructive = any(
            is_step_destructive(
                s.tool_name,
                s.parameters,
                risk_level=RiskLevel(s.risk_level),
            )
            or s.policy_decision == PolicyDecision.REQUIRE_APPROVAL
            for s in outcome.steps
        )
        snapshot = sanitize_payload_for_audit(
            {
                "intent": intent,
                "confidence": confidence,
                "user_request": user_request,
                "summary": proposal.summary,
                "user_explanation": proposal.user_explanation,
                "estimated_complexity": proposal.estimated_complexity.value,
                "conversation_id": str(conversation_id) if conversation_id else None,
                "provider_id": provider_id,
                "model_id": model_id,
                "steps": [
                    {
                        "step_id": s.step_id,
                        "tool_name": s.tool_name,
                        "description": s.description,
                        "parameters": s.parameters,
                        "depends_on": s.depends_on,
                    }
                    for s in outcome.steps
                ],
            }
        )
        return (
            snapshot if isinstance(snapshot, dict) else {},
            outcome.has_approval_required_steps,
            destructive,
        )

    def validate_schedule_payload(
        self,
        *,
        trigger_type: TriggerType,
        trigger_configuration: dict[str, Any],
        timezone_name: str,
        dst_policy: DSTResolutionPolicy,
        now: datetime | None = None,
        count: int = 5,
    ) -> tuple[dict[str, Any], list[datetime]]:
        trigger, normalized, tz = self._triggers.normalize_and_build_trigger(
            trigger_type=trigger_type,
            trigger_configuration=trigger_configuration,
            timezone_name=timezone_name,
            dst_policy=dst_policy,
            now=now,
        )
        upcoming = self._triggers.compute_upcoming_runs(
            trigger,
            tz=tz,
            dst_policy=dst_policy,
            after=now,
            count=count,
        )
        return normalized, upcoming
