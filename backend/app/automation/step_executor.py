"""Single-step revalidation, authorization, and thread-safe authorized execution."""

import asyncio
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.automation.exceptions import ExecutionError
from app.automation.execution_context import (
    SafeExecutionContext,
    resolve_step_parameters,
)
from app.automation.execution_events import ExecutionEventManager
from app.automation.execution_result import sanitize_and_bound_step_output
from app.automation.execution_state import transition_step_status
from app.automation.execution_validator import ExecutionValidator
from app.core.constants import (
    ApprovalStatus,
    ExecutionErrorCode,
    ExecutionStepStatus,
    LogLevel,
    TaskStepStatus,
)
from app.core.exceptions import (
    AppException,
    DomainValidationError,
    NotFoundError,
    PermissionDeniedError,
)
from app.core.logging import redact_sensitive_text
from app.core.security import sanitize_payload_for_audit
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.approval import Approval
from app.models.automation_execution import (
    AutomationExecution,
    AutomationExecutionStep,
)
from app.models.task_step import TaskStep
from app.schemas.approval import ApprovalCreate
from app.security.audit_manager import AuditManager
from app.security.permission_manager import PermissionManager
from app.services import approval_service
from app.tools.base.tool_context import ToolContext
from app.tools.registry import ToolRegistry
from app.utils.datetime_utils import utc_now


@dataclass(frozen=True, slots=True)
class StepRunOutcome:
    """Normalized outcome of attempting to run one execution step."""

    status: ExecutionStepStatus
    approval_id: UUID | None = None
    error_code: str | None = None
    error_message: str | None = None


class StepExecutor:
    """Execute one AutomationExecutionStep exclusively via PermissionManager + ToolRegistry."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        permission_manager: PermissionManager,
        validator: ExecutionValidator,
        audit_manager: AuditManager | None = None,
        raw_event_manager: EventManager | None = None,
    ) -> None:
        self._registry = tool_registry
        self._permissions = permission_manager
        self._validator = validator
        self._audit = audit_manager or AuditManager()
        self._raw_event_manager = raw_event_manager

    def _sync_task_step(
        self,
        db: Session,
        step: AutomationExecutionStep,
        task_status: TaskStepStatus,
    ) -> None:
        task_step = db.get(TaskStep, step.task_step_id)
        if task_step is None:
            return
        task_step.status = task_status.value
        task_step.input_data = step.resolved_parameters or step.raw_parameters
        task_step.output_data = step.output_data if isinstance(step.output_data, dict) else None
        task_step.error_message = step.error_message
        if step.started_at is not None:
            task_step.started_at = step.started_at
        if step.completed_at is not None:
            task_step.completed_at = step.completed_at

    def _record_step_failure(
        self,
        db: Session,
        execution: AutomationExecution,
        step: AutomationExecutionStep,
        *,
        step_status: ExecutionStepStatus,
        task_status: TaskStepStatus,
        error_code: ExecutionErrorCode,
        message: str,
        level: LogLevel,
        event_manager: ExecutionEventManager | None,
    ) -> StepRunOutcome:
        safe_message = redact_sensitive_text(message)
        step.error_code = error_code.value
        step.error_message = safe_message
        step.result_summary = safe_message
        transition_step_status(step, step_status)
        self._sync_task_step(db, step, task_status)
        self._audit.record(
            db,
            task_id=execution.task_id,
            task_step_id=step.task_step_id,
            level=level,
            event_type="execution.step_failed",
            message=safe_message,
            metadata={
                "execution_id": str(execution.id),
                "plan_id": str(execution.plan_id),
                "step_id": step.step_id,
                "tool_name": step.tool_name,
                "error_code": error_code.value,
                "approval_id": str(step.approval_id) if step.approval_id else None,
            },
        )
        db.commit()
        if event_manager is not None:
            event_manager.emit(
                execution,
                EventType.EXECUTION_STEP_FAILED,
                {
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "step_status": step.status,
                    "error_code": error_code.value,
                    "error_message": safe_message,
                },
            )
        return StepRunOutcome(
            status=step_status,
            approval_id=step.approval_id,
            error_code=error_code.value,
            error_message=safe_message,
        )

    def _map_permission_error(self, exc: PermissionDeniedError) -> ExecutionErrorCode:
        lower = exc.message.lower()
        if "already been consumed" in lower or "consumed atomically" in lower:
            return ExecutionErrorCode.APPROVAL_ALREADY_CONSUMED
        if "snapshot does not match" in lower or "not 'approved'" in lower:
            return ExecutionErrorCode.APPROVAL_INVALID
        if "denied" in lower or "outside" in lower or "protected" in lower:
            return ExecutionErrorCode.POLICY_BLOCKED
        return ExecutionErrorCode.AUTHORIZATION_FAILED

    async def execute_step(
        self,
        db: Session,
        execution: AutomationExecution,
        step: AutomationExecutionStep,
        *,
        prerequisite_outputs: dict[str, dict[str, Any]],
        context: SafeExecutionContext,
        approval_id_override: UUID | None = None,
        step_timeout_seconds: float = 30.0,
        event_manager: ExecutionEventManager | None = None,
    ) -> StepRunOutcome:
        """Revalidate, authorize, and execute a single step asynchronously."""
        if context.cancellation_token.is_set():
            raise ExecutionError(
                ExecutionErrorCode.EXECUTION_CANCELLED,
                f"Execution cancelled before starting step '{step.step_id}'.",
            )

        execution.current_step_id = step.step_id
        if step.status not in {
            ExecutionStepStatus.VALIDATING.value,
            ExecutionStepStatus.READY.value,
        }:
            transition_step_status(step, ExecutionStepStatus.VALIDATING)
        db.commit()

        # 1. Resolve strict declared prerequisite outputs
        try:
            resolved_params = resolve_step_parameters(
                dict(step.raw_parameters or {}),
                depends_on=list(step.depends_on or []),
                step_outputs=prerequisite_outputs,
            )
        except ExecutionError as exc:
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.FAILED,
                task_status=TaskStepStatus.FAILED,
                error_code=exc.execution_error_code,
                message=exc.message,
                level=LogLevel.ERROR,
                event_manager=event_manager,
            )

        # 2. Deterministic schema, registry, enabled-state, and path/policy revalidation
        try:
            assessment = self._validator.revalidate_step(
                db,
                tool_name=step.tool_name,
                parameters=resolved_params,
                allow_output_refs=False,
            )
        except ExecutionError as exc:
            blocked_codes = {
                ExecutionErrorCode.TOOL_DISABLED,
                ExecutionErrorCode.POLICY_BLOCKED,
                ExecutionErrorCode.AUTHORIZATION_FAILED,
            }
            step_status = (
                ExecutionStepStatus.BLOCKED
                if exc.execution_error_code in blocked_codes
                else ExecutionStepStatus.FAILED
            )
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=step_status,
                task_status=TaskStepStatus.FAILED,
                error_code=exc.execution_error_code,
                message=exc.message,
                level=LogLevel.WARNING
                if step_status == ExecutionStepStatus.BLOCKED
                else LogLevel.ERROR,
                event_manager=event_manager,
            )

        normalized_params = dict(assessment["parameters"])
        sanitized_params = sanitize_payload_for_audit(normalized_params)
        step.resolved_parameters = (
            sanitized_params if isinstance(sanitized_params, dict) else normalized_params
        )
        step.risk_level = assessment["risk_level"].value
        step.policy_decision = assessment["policy_decision"].value
        step.requires_approval = bool(assessment["requires_approval"])
        step.is_destructive = bool(assessment["is_destructive"])
        target = str(assessment["target"])

        tool = self._registry.get(step.tool_name)
        record = self._registry.get_record(db, step.tool_name)

        # 3. Verify or request explicit single-use approval when policy requires it
        effective_approval_id = approval_id_override or step.approval_id
        if step.requires_approval:
            if effective_approval_id is None:
                approval = approval_service.create_approval_request(
                    db,
                    ApprovalCreate(
                        task_id=execution.task_id,
                        task_step_id=step.task_step_id,
                        action_type=tool.definition.name,
                        target=target,
                        parameters_snapshot=normalized_params,
                    ),
                    event_manager=self._raw_event_manager,
                )
                step.approval_id = approval.id
                transition_step_status(step, ExecutionStepStatus.AWAITING_APPROVAL)
                self._sync_task_step(db, step, TaskStepStatus.AWAITING_APPROVAL)
                self._audit.record(
                    db,
                    task_id=execution.task_id,
                    task_step_id=step.task_step_id,
                    level=LogLevel.INFO,
                    event_type="execution.awaiting_approval",
                    message=f"Step '{step.step_id}' requires approval for '{step.tool_name}' on '{target}'.",
                    metadata={
                        "execution_id": str(execution.id),
                        "plan_id": str(execution.plan_id),
                        "step_id": step.step_id,
                        "approval_id": str(approval.id),
                    },
                )
                db.commit()
                return StepRunOutcome(
                    status=ExecutionStepStatus.AWAITING_APPROVAL,
                    approval_id=approval.id,
                )

            approval_row = db.get(Approval, effective_approval_id)
            if approval_row is None:
                return self._record_step_failure(
                    db,
                    execution,
                    step,
                    step_status=ExecutionStepStatus.BLOCKED,
                    task_status=TaskStepStatus.FAILED,
                    error_code=ExecutionErrorCode.APPROVAL_INVALID,
                    message=f"Approval '{effective_approval_id}' does not exist.",
                    level=LogLevel.WARNING,
                    event_manager=event_manager,
                )

            step.approval_id = approval_row.id
            if approval_row.consumed_at is not None:
                return self._record_step_failure(
                    db,
                    execution,
                    step,
                    step_status=ExecutionStepStatus.BLOCKED,
                    task_status=TaskStepStatus.FAILED,
                    error_code=ExecutionErrorCode.APPROVAL_ALREADY_CONSUMED,
                    message=f"Approval '{approval_row.id}' has already been consumed.",
                    level=LogLevel.WARNING,
                    event_manager=event_manager,
                )

            if approval_row.task_id != execution.task_id or (
                approval_row.task_step_id is not None
                and approval_row.task_step_id != step.task_step_id
            ):
                return self._record_step_failure(
                    db,
                    execution,
                    step,
                    step_status=ExecutionStepStatus.BLOCKED,
                    task_status=TaskStepStatus.FAILED,
                    error_code=ExecutionErrorCode.APPROVAL_INVALID,
                    message="Approval does not belong to this execution step.",
                    level=LogLevel.WARNING,
                    event_manager=event_manager,
                )

            if approval_row.status == ApprovalStatus.PENDING.value:
                transition_step_status(step, ExecutionStepStatus.AWAITING_APPROVAL)
                self._sync_task_step(db, step, TaskStepStatus.AWAITING_APPROVAL)
                db.commit()
                return StepRunOutcome(
                    status=ExecutionStepStatus.AWAITING_APPROVAL,
                    approval_id=approval_row.id,
                )

            if approval_row.status != ApprovalStatus.APPROVED.value:
                return self._record_step_failure(
                    db,
                    execution,
                    step,
                    step_status=ExecutionStepStatus.BLOCKED,
                    task_status=TaskStepStatus.FAILED,
                    error_code=ExecutionErrorCode.APPROVAL_INVALID,
                    message=f"Approval '{approval_row.id}' is '{approval_row.status}', not 'approved'.",
                    level=LogLevel.WARNING,
                    event_manager=event_manager,
                )

        # 4. Obtain sealed ExecutionAuthorization (atomically consuming approval when not dry_run)
        try:
            perm_result = self._permissions.authorize_tool_execution(
                db=db,
                tool_name=tool.definition.name,
                tool_enabled=record.enabled,
                category=tool.definition.category,
                default_risk=tool.definition.default_risk,
                parameters=normalized_params,
                target=target,
                allowed_roots=context.allowed_roots,
                approval_id=effective_approval_id,
                dry_run=context.dry_run,
            )
        except NotFoundError as exc:
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.BLOCKED,
                task_status=TaskStepStatus.FAILED,
                error_code=ExecutionErrorCode.APPROVAL_INVALID,
                message=exc.message,
                level=LogLevel.WARNING,
                event_manager=event_manager,
            )
        except PermissionDeniedError as exc:
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.BLOCKED,
                task_status=TaskStepStatus.FAILED,
                error_code=self._map_permission_error(exc),
                message=exc.message,
                level=LogLevel.WARNING,
                event_manager=event_manager,
            )

        if not perm_result.allowed or perm_result.authorization is None:
            code = (
                ExecutionErrorCode.APPROVAL_REQUIRED
                if perm_result.requires_approval
                else ExecutionErrorCode.POLICY_BLOCKED
            )
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.BLOCKED,
                task_status=TaskStepStatus.FAILED,
                error_code=code,
                message=perm_result.evaluation.reason,
                level=LogLevel.WARNING,
                event_manager=event_manager,
            )

        if step.requires_approval and not context.dry_run and perm_result.verified_approval is not None:
            step.approval_consumed = True

        # 5. Transition to RUNNING and dispatch sealed execution without passing DB session across thread
        if step.status != ExecutionStepStatus.READY.value:
            transition_step_status(step, ExecutionStepStatus.READY)
        transition_step_status(step, ExecutionStepStatus.RUNNING)
        self._sync_task_step(db, step, TaskStepStatus.RUNNING)
        db.commit()

        if event_manager is not None:
            event_manager.emit(
                execution,
                EventType.EXECUTION_STEP_STARTED,
                {
                    "step_id": step.step_id,
                    "sequence": step.sequence,
                    "tool_name": step.tool_name,
                    "approval_id": str(step.approval_id) if step.approval_id else None,
                    "approval_consumed": step.approval_consumed,
                },
            )

        tool_context = ToolContext(
            allowed_roots=context.allowed_roots,
            task_id=context.task_id,
            task_step_id=step.task_step_id,
            approval_id=perm_result.authorization.approval_id,
            dry_run=context.dry_run,
            metadata={
                "execution_id": str(context.execution_id),
                "plan_id": str(context.plan_id),
                "step_id": step.step_id,
                "request_id": context.request_id,
            },
        )

        started_mono = utc_now()
        try:
            tool_result = await asyncio.wait_for(
                asyncio.to_thread(
                    self._registry.execute_authorized,
                    tool,
                    perm_result.authorization,
                    tool_context,
                ),
                timeout=step_timeout_seconds,
            )
        except TimeoutError:
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.FAILED,
                task_status=TaskStepStatus.FAILED,
                error_code=ExecutionErrorCode.EXECUTION_TIMEOUT,
                message=f"Step '{step.step_id}' exceeded timeout of {step_timeout_seconds:.1f}s.",
                level=LogLevel.ERROR,
                event_manager=event_manager,
            )
        except PermissionDeniedError as exc:
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.BLOCKED,
                task_status=TaskStepStatus.FAILED,
                error_code=self._map_permission_error(exc),
                message=exc.message,
                level=LogLevel.WARNING,
                event_manager=event_manager,
            )
        except DomainValidationError as exc:
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.FAILED,
                task_status=TaskStepStatus.FAILED,
                error_code=ExecutionErrorCode.PARAMETER_VALIDATION_FAILED,
                message=exc.message,
                level=LogLevel.ERROR,
                event_manager=event_manager,
            )
        except AppException as exc:
            mapped_code = ExecutionErrorCode.STEP_EXECUTION_FAILED
            step_status = ExecutionStepStatus.FAILED
            err_code_str = getattr(exc, "error_code", "")
            if err_code_str in {
                "PROTECTED_PROCESS",
                "FILESYSTEM_ACCESS_DENIED",
                "APPLICATION_NOT_REGISTERED",
                "NAVIGATION_BLOCKED",
                "PRIVATE_NETWORK_BLOCKED",
                "REDIRECT_BLOCKED",
                "DOWNLOAD_BLOCKED",
                "UNSUPPORTED_FILE_TYPE",
            }:
                step_status = ExecutionStepStatus.BLOCKED
                mapped_code = ExecutionErrorCode.POLICY_BLOCKED
            elif err_code_str == "APPROVAL_REQUIRED":
                step_status = ExecutionStepStatus.BLOCKED
                mapped_code = ExecutionErrorCode.APPROVAL_REQUIRED
            elif err_code_str == "NAVIGATION_TIMEOUT":
                mapped_code = ExecutionErrorCode.EXECUTION_TIMEOUT
            elif err_code_str in {
                "INPUT_VALIDATION_FAILED",
                "INVALID_SCREEN_COORDINATES",
                "INVALID_URL",
            }:
                mapped_code = ExecutionErrorCode.PARAMETER_VALIDATION_FAILED
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=step_status,
                task_status=TaskStepStatus.FAILED,
                error_code=mapped_code,
                message=f"[{err_code_str}] {exc.message}" if err_code_str else exc.message,
                level=LogLevel.WARNING if step_status == ExecutionStepStatus.BLOCKED else LogLevel.ERROR,
                event_manager=event_manager,
            )
        except Exception as exc:  # noqa: BLE001 - sanitize unexpected tool failures without leaking tracebacks
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.FAILED,
                task_status=TaskStepStatus.FAILED,
                error_code=ExecutionErrorCode.STEP_EXECUTION_FAILED,
                message=f"Step execution failed unexpectedly ({type(exc).__name__}).",
                level=LogLevel.ERROR,
                event_manager=event_manager,
            )

        elapsed_ms = (
            float(tool_result.duration_ms)
            if tool_result.duration_ms
            else max(0.0, (utc_now() - started_mono).total_seconds() * 1000.0)
        )
        bounded_output = sanitize_and_bound_step_output(tool_result)
        step.duration_ms = round(elapsed_ms, 2)
        step.output_data = bounded_output
        step.result_summary = redact_sensitive_text(tool_result.message)

        if not tool_result.success:
            err_msg = redact_sensitive_text(tool_result.error or tool_result.message)
            return self._record_step_failure(
                db,
                execution,
                step,
                step_status=ExecutionStepStatus.FAILED,
                task_status=TaskStepStatus.FAILED,
                error_code=ExecutionErrorCode.STEP_EXECUTION_FAILED,
                message=err_msg,
                level=LogLevel.ERROR,
                event_manager=event_manager,
            )

        step.error_code = None
        step.error_message = None
        transition_step_status(step, ExecutionStepStatus.SUCCEEDED)
        self._sync_task_step(db, step, TaskStepStatus.COMPLETED)
        self._audit.record(
            db,
            task_id=execution.task_id,
            task_step_id=step.task_step_id,
            level=LogLevel.INFO,
            event_type="execution.step_completed",
            message=f"Step '{step.step_id}' ({step.tool_name}) completed in {step.duration_ms:.1f}ms.",
            metadata={
                "execution_id": str(execution.id),
                "plan_id": str(execution.plan_id),
                "step_id": step.step_id,
                "tool_name": step.tool_name,
                "approval_id": str(step.approval_id) if step.approval_id else None,
                "approval_consumed": step.approval_consumed,
                "duration_ms": step.duration_ms,
                "dry_run": context.dry_run,
            },
        )
        db.commit()
        if event_manager is not None:
            event_manager.emit(
                execution,
                EventType.EXECUTION_STEP_COMPLETED,
                {
                    "step_id": step.step_id,
                    "tool_name": step.tool_name,
                    "step_status": step.status,
                    "duration_ms": step.duration_ms,
                    "result_summary": step.result_summary,
                },
            )
        return StepRunOutcome(status=ExecutionStepStatus.SUCCEEDED, approval_id=step.approval_id)
