"""Reusable Workflow template management and AutomationEngine-enforced execution."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.orchestration.exceptions import AIOrchestrationError
from app.ai.orchestration.plan_validator import PlanValidator
from app.ai.orchestration.schemas import AIPlanProposal, PlanStepProposal
from app.automation.engine import AutomationEngine
from app.core.constants import (
    ConversationStatus,
    ExecutionStatus,
    OrchestrationIntent,
    PlanComplexity,
    WorkflowIntelligenceErrorCode,
)
from app.core.security import sanitize_payload_for_audit
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.conversation import Conversation
from app.models.workflow import Workflow
from app.models.workflow_intelligence import WorkflowPattern
from app.schemas.conversation import ConversationCreate
from app.services import conversation_service
from app.utils.datetime_utils import utc_now
from app.workflow_intelligence.exceptions import WorkflowIntelligenceError
from app.workflow_intelligence.schemas import (
    ReusableWorkflowSaveRequest,
    ReusableWorkflowUpdateRequest,
    WorkflowRunRequest,
    WorkflowRunResponse,
)


class WorkflowTemplateService:
    """Create, update, pause, delete, and securely execute reusable Workflows via AutomationEngine."""

    def __init__(self, *, validator: PlanValidator) -> None:
        self._validator = validator

    def _validate_steps_payload(
        self,
        db: Session,
        *,
        name: str,
        description: str | None,
        raw_steps: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not raw_steps:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.EXECUTION_NOT_ELIGIBLE,
                "A reusable workflow must include at least one validated step.",
            )

        proposals: list[PlanStepProposal] = []
        for idx, item in enumerate(raw_steps, start=1):
            step_id = str(item.get("step_id") or f"step_{idx}")
            tool_name = str(item.get("tool_name") or "").strip()
            step_desc = str(item.get("description") or f"Execute {tool_name}").strip()
            params = item.get("parameters") if isinstance(item.get("parameters"), dict) else {}
            depends_on = [str(d) for d in (item.get("depends_on") or [])]
            proposals.append(
                PlanStepProposal(
                    step_id=step_id,
                    tool_name=tool_name,
                    description=step_desc,
                    parameters=dict(params),
                    depends_on=depends_on,
                )
            )

        try:
            outcome = self._validator.validate(
                db,
                AIPlanProposal(
                    summary=name[:500],
                    requires_clarification=False,
                    estimated_complexity=(
                        PlanComplexity.HIGH if len(proposals) >= 5 else PlanComplexity.MEDIUM
                    ),
                    user_explanation=(description or name)[:4000],
                    steps=proposals,
                ),
            )
        except AIOrchestrationError as exc:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_POLICY_DENIED,
                f"Workflow definition failed validation: {exc.message}",
            ) from exc

        if not outcome.is_validated or outcome.has_blocked_steps:
            reason = "; ".join(outcome.errors) if outcome.errors else "Security policy denied step."
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_POLICY_DENIED,
                f"Workflow definition rejected by policy engine: {reason}",
            )

        return [
            {
                "step_id": st.step_id,
                "tool_name": st.tool_name,
                "description": st.description,
                "parameters": sanitize_payload_for_audit(st.parameters),
                "depends_on": list(st.depends_on),
                "risk_level": st.risk_level.value,
                "requires_approval": st.requires_approval,
            }
            for st in outcome.steps
        ]

    def list_workflows(self, db: Session) -> list[Workflow]:
        return list(db.scalars(select(Workflow).order_by(Workflow.updated_at.desc())).all())

    def get_workflow(self, db: Session, workflow_id: UUID) -> Workflow:
        row = db.get(Workflow, workflow_id)
        if row is None:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_NOT_FOUND,
                f"Reusable workflow '{workflow_id}' was not found.",
                details={"workflow_id": str(workflow_id)},
            )
        return row

    def save_workflow(self, db: Session, payload: ReusableWorkflowSaveRequest) -> Workflow:
        existing = db.scalar(select(Workflow).where(Workflow.name == payload.name))
        if existing is not None:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_CONFLICT,
                f"A reusable workflow named '{payload.name}' already exists.",
            )

        pattern: WorkflowPattern | None = None
        raw_steps = list(payload.steps or [])
        if payload.pattern_id is not None:
            pattern = db.get(WorkflowPattern, payload.pattern_id)
            if pattern is None:
                raise WorkflowIntelligenceError(
                    WorkflowIntelligenceErrorCode.PATTERN_NOT_FOUND,
                    f"WorkflowPattern '{payload.pattern_id}' was not found.",
                )
            if not raw_steps:
                raw_steps = list((pattern.workflow_definition or {}).get("steps") or [])

        validated_steps = self._validate_steps_payload(
            db,
            name=payload.name,
            description=payload.description,
            raw_steps=raw_steps,
        )
        definition: dict[str, Any] = {
            "steps": validated_steps,
            "tools": [st["tool_name"] for st in validated_steps],
            "source_pattern_id": str(pattern.id) if pattern is not None else None,
        }
        row = Workflow(
            name=payload.name,
            description=payload.description or (pattern.description if pattern else None),
            definition=definition,
            enabled=payload.enabled,
        )
        db.add(row)
        db.flush()
        if pattern is not None:
            pattern.workflow_id = row.id
        db.commit()
        db.refresh(row)
        return row

    def update_workflow(
        self,
        db: Session,
        workflow_id: UUID,
        payload: ReusableWorkflowUpdateRequest,
    ) -> Workflow:
        row = self.get_workflow(db, workflow_id)
        if payload.name is not None and payload.name.strip() != row.name:
            dup = db.scalar(select(Workflow).where(Workflow.name == payload.name.strip()))
            if dup is not None and dup.id != row.id:
                raise WorkflowIntelligenceError(
                    WorkflowIntelligenceErrorCode.WORKFLOW_CONFLICT,
                    f"Workflow name '{payload.name.strip()}' is already taken.",
                )
            row.name = payload.name.strip()

        if "description" in payload.model_fields_set:
            row.description = payload.description
        if payload.enabled is not None:
            row.enabled = payload.enabled
        if payload.steps is not None:
            validated_steps = self._validate_steps_payload(
                db,
                name=row.name,
                description=row.description,
                raw_steps=payload.steps,
            )
            new_def = dict(row.definition or {})
            new_def["steps"] = validated_steps
            new_def["tools"] = [st["tool_name"] for st in validated_steps]
            row.definition = new_def

        row.updated_at = utc_now()
        db.commit()
        db.refresh(row)
        return row

    def delete_workflow(self, db: Session, workflow_id: UUID) -> UUID:
        row = self.get_workflow(db, workflow_id)
        deleted_id = row.id
        try:
            db.delete(row)
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_CONFLICT,
                "Cannot delete workflow because active or historical schedules still reference it; disable it instead.",
            ) from exc
        return deleted_id

    async def run_workflow(
        self,
        db: Session,
        workflow_id: UUID,
        *,
        automation_engine: AutomationEngine,
        payload: WorkflowRunRequest,
        request_id: str | None = None,
    ) -> WorkflowRunResponse:
        """Compile workflow steps into a freshly validated AIPlan and run strictly via AutomationEngine."""
        row = self.get_workflow(db, workflow_id)
        if not row.enabled:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_POLICY_DENIED,
                f"Workflow '{row.name}' is currently paused/disabled.",
            )

        raw_steps = list((row.definition or {}).get("steps") or [])
        if not raw_steps:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.EXECUTION_NOT_ELIGIBLE,
                f"Workflow '{row.name}' contains no executable steps.",
            )

        overrides = payload.parameter_overrides or {}
        defined_step_ids = {
            str(item.get("step_id") or f"step_{idx}")
            for idx, item in enumerate(raw_steps, start=1)
        }
        unknown_overrides = sorted(set(overrides.keys()) - defined_step_ids)
        if unknown_overrides:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_POLICY_DENIED,
                f"Parameter overrides reference unknown step IDs: {', '.join(unknown_overrides)}.",
            )

        proposals = []
        for idx, item in enumerate(raw_steps, start=1):
            step_id = str(item.get("step_id") or f"step_{idx}")
            merged_params = dict(item.get("parameters") or {})
            if step_id in overrides:
                merged_params.update(dict(overrides[step_id] or {}))
            proposals.append(
                PlanStepProposal(
                    step_id=step_id,
                    tool_name=str(item["tool_name"]),
                    description=str(item.get("description") or row.name),
                    parameters=merged_params,
                    depends_on=list(item.get("depends_on") or []),
                )
            )
        try:
            outcome = self._validator.validate(
                db,
                AIPlanProposal(
                    summary=row.name[:500],
                    requires_clarification=False,
                    estimated_complexity=(
                        PlanComplexity.HIGH if len(proposals) >= 5 else PlanComplexity.MEDIUM
                    ),
                    user_explanation=(row.description or f"Reusable workflow '{row.name}'")[:4000],
                    steps=proposals,
                ),
            )
        except AIOrchestrationError as exc:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_POLICY_DENIED,
                f"Workflow '{row.name}' failed live revalidation: {exc.message}",
            ) from exc

        if not outcome.is_validated or outcome.has_blocked_steps:
            raise WorkflowIntelligenceError(
                WorkflowIntelligenceErrorCode.WORKFLOW_POLICY_DENIED,
                f"Workflow '{row.name}' blocked by live policy checks: {'; '.join(outcome.errors)}",
            )

        conversation: Conversation = conversation_service.create_conversation(
            db,
            ConversationCreate(
                title=f"Workflow Run: {row.name}"[:120],
                status=ConversationStatus.ACTIVE,
            ),
        )
        now = utc_now()
        plan = AIPlan(
            conversation_id=conversation.id,
            intent=OrchestrationIntent.WORKFLOW_REQUEST.value,
            confidence=1.0,
            user_request=f"Run reusable workflow '{row.name}'",
            summary=row.name[:500],
            user_explanation=(row.description or f"Execute reusable workflow '{row.name}'")[:4000],
            status=outcome.status.value,
            estimated_complexity=(
                PlanComplexity.HIGH.value if len(outcome.steps) >= 5 else PlanComplexity.MEDIUM.value
            ),
            requires_clarification=False,
            clarification_question=None,
            collected_parameters={},
            missing_parameters=None,
            validation_errors=outcome.errors or None,
            provider_id="workflow_template",
            model_id=str(row.id),
            is_validated=True,
            created_at=now,
            updated_at=now,
        )
        for st in outcome.steps:
            plan.steps.append(
                AIPlanStep(
                    step_id=st.step_id,
                    sequence=st.sequence,
                    tool_name=st.tool_name,
                    description=st.description,
                    parameters=sanitize_payload_for_audit(st.parameters),
                    depends_on=list(st.depends_on),
                    risk_level=st.risk_level.value,
                    policy_decision=st.policy_decision.value,
                    requires_approval=st.requires_approval,
                    policy_reason=st.policy_reason,
                    validation_status=st.validation_status,
                    created_at=now,
                )
            )
        db.add(plan)
        db.commit()
        db.refresh(plan)

        execution = await automation_engine.create_execution(
            db,
            plan_id=plan.id,
            dry_run=payload.dry_run,
            auto_start=payload.auto_start,
            approval_ids=payload.approval_ids,
            request_id=request_id,
        )
        return WorkflowRunResponse(
            workflow_id=row.id,
            plan_id=plan.id,
            execution_id=execution.id,
            status=ExecutionStatus(execution.status),
            total_steps=execution.total_steps,
            completed_steps=execution.completed_steps,
            requires_approval=(
                execution.status == ExecutionStatus.AWAITING_APPROVAL.value
                or outcome.has_approval_required_steps
            ),
        )
