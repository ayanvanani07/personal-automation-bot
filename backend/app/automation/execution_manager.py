"""Execution lifecycle persistence, atomic locking, cancellation, retry, and recovery."""

from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.automation.exceptions import ExecutionError
from app.automation.execution_cancellation import ExecutionCancellationRegistry
from app.automation.execution_events import ExecutionEventManager
from app.automation.execution_state import (
    transition_execution_status,
    transition_step_status,
)
from app.automation.execution_validator import (
    ExecutionValidator,
    is_step_destructive,
)
from app.core.constants import (
    ExecutionErrorCode,
    ExecutionStatus,
    ExecutionStepStatus,
    LogLevel,
    RiskLevel,
    TaskStatus,
    TaskStepStatus,
)
from app.core.security import sanitize_payload_for_audit
from app.events.event_types import EventType
from app.models.ai_plan import AIPlan
from app.models.automation_execution import (
    AutomationExecution,
    AutomationExecutionStep,
)
from app.models.task import Task
from app.models.task_step import TaskStep
from app.security.audit_manager import AuditManager
from app.utils.datetime_utils import utc_now

_RECOVERABLE_ACTIVE_STATUSES: tuple[str, ...] = (
    ExecutionStatus.CREATED.value,
    ExecutionStatus.VALIDATING.value,
    ExecutionStatus.RUNNING.value,
    ExecutionStatus.CANCELLING.value,
)


class ExecutionManager:
    """Create, lock, query, reconcile, and recover AutomationExecution runs."""

    def __init__(
        self,
        *,
        validator: ExecutionValidator,
        cancellation_registry: ExecutionCancellationRegistry | None = None,
        audit_manager: AuditManager | None = None,
    ) -> None:
        self._validator = validator
        self._cancellations = cancellation_registry or ExecutionCancellationRegistry()
        self._audit = audit_manager or AuditManager()

    @property
    def cancellations(self) -> ExecutionCancellationRegistry:
        return self._cancellations

    def get_execution(self, db: Session, execution_id: UUID) -> AutomationExecution:
        """Load an AutomationExecution with ordered steps or raise EXECUTION_NOT_FOUND."""
        stmt = (
            select(AutomationExecution)
            .options(selectinload(AutomationExecution.steps))
            .where(AutomationExecution.id == execution_id)
        )
        execution = db.scalar(stmt)
        if execution is None:
            raise ExecutionError(
                ExecutionErrorCode.EXECUTION_NOT_FOUND,
                f"Execution '{execution_id}' was not found.",
                details={"execution_id": str(execution_id)},
            )
        return execution

    def get_by_plan_id(self, db: Session, plan_id: UUID) -> AutomationExecution | None:
        """Return existing AutomationExecution for a plan ID if one already exists."""
        stmt = (
            select(AutomationExecution)
            .options(selectinload(AutomationExecution.steps))
            .where(AutomationExecution.plan_id == plan_id)
        )
        return db.scalar(stmt)

    def list_executions(
        self,
        db: Session,
        *,
        status: ExecutionStatus | None = None,
        conversation_id: UUID | None = None,
        plan_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[AutomationExecution], int]:
        count_stmt = select(func.count()).select_from(AutomationExecution)
        items_stmt = select(AutomationExecution)
        if status is not None:
            count_stmt = count_stmt.where(AutomationExecution.status == status.value)
            items_stmt = items_stmt.where(AutomationExecution.status == status.value)
        if conversation_id is not None:
            count_stmt = count_stmt.where(AutomationExecution.conversation_id == conversation_id)
            items_stmt = items_stmt.where(AutomationExecution.conversation_id == conversation_id)
        if plan_id is not None:
            count_stmt = count_stmt.where(AutomationExecution.plan_id == plan_id)
            items_stmt = items_stmt.where(AutomationExecution.plan_id == plan_id)

        total = db.scalar(count_stmt) or 0
        items = list(
            db.scalars(
                items_stmt.order_by(
                    AutomationExecution.created_at.desc(),
                    AutomationExecution.id.desc(),
                )
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, int(total)

    def create_execution(
        self,
        db: Session,
        *,
        plan_id: UUID,
        dry_run: bool = False,
        approval_ids: dict[str, UUID] | None = None,
        request_id: str | None = None,
        event_manager: ExecutionEventManager | None = None,
    ) -> AutomationExecution:
        """Create a persistent execution record tied strictly 1:1 to a validated AIPlan."""
        plan_stmt = select(AIPlan).options(selectinload(AIPlan.steps)).where(AIPlan.id == plan_id)
        plan = db.scalar(plan_stmt)
        if plan is None:
            raise ExecutionError(
                ExecutionErrorCode.PLAN_NOT_FOUND,
                f"AIPlan '{plan_id}' was not found.",
                details={"plan_id": str(plan_id)},
            )

        existing = self.get_by_plan_id(db, plan.id)
        if existing is not None:
            raise ExecutionError(
                ExecutionErrorCode.EXECUTION_ALREADY_EXISTS,
                f"Plan '{plan.id}' already has execution '{existing.id}'.",
                details={"plan_id": str(plan.id), "execution_id": str(existing.id)},
            )

        assessments = self._validator.validate_plan_for_execution(db, plan)

        task = Task(
            conversation_id=plan.conversation_id,
            title=plan.summary[:255],
            description=plan.user_request,
            status=TaskStatus.PENDING.value,
            priority=5,
        )
        db.add(task)
        db.flush()

        task_steps: list[TaskStep] = []
        for plan_step, assessment in zip(plan.steps, assessments, strict=True):
            safe_input = sanitize_payload_for_audit(dict(plan_step.parameters or {}))
            t_step = TaskStep(
                task_id=task.id,
                sequence=plan_step.sequence,
                name=plan_step.tool_name,
                description=plan_step.description,
                status=TaskStepStatus.PENDING.value,
                input_data=safe_input if isinstance(safe_input, dict) else {},
            )
            db.add(t_step)
            task_steps.append(t_step)
        db.flush()

        execution = AutomationExecution(
            plan_id=plan.id,
            conversation_id=plan.conversation_id,
            task_id=task.id,
            status=ExecutionStatus.CREATED.value,
            total_steps=len(plan.steps),
            completed_steps=0,
            failed_steps=0,
            skipped_steps=0,
            dry_run=dry_run,
            request_id=request_id,
        )
        db.add(execution)
        db.flush()

        provided_approvals = approval_ids or {}
        for plan_step, task_step, assessment in zip(
            plan.steps, task_steps, assessments, strict=True
        ):
            safe_raw = sanitize_payload_for_audit(dict(plan_step.parameters or {}))
            exec_step = AutomationExecutionStep(
                execution_id=execution.id,
                plan_step_id=plan_step.id,
                task_step_id=task_step.id,
                approval_id=provided_approvals.get(plan_step.step_id),
                step_id=plan_step.step_id,
                sequence=plan_step.sequence,
                tool_name=plan_step.tool_name,
                description=plan_step.description,
                raw_parameters=safe_raw if isinstance(safe_raw, dict) else {},
                depends_on=[str(dep) for dep in (plan_step.depends_on or [])],
                status=ExecutionStepStatus.PENDING.value,
                risk_level=assessment["risk_level"].value,
                policy_decision=assessment["policy_decision"].value,
                requires_approval=bool(assessment["requires_approval"]),
                is_destructive=bool(assessment["is_destructive"]),
            )
            db.add(exec_step)

        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ExecutionError(
                ExecutionErrorCode.EXECUTION_ALREADY_EXISTS,
                f"Execution already exists for plan '{plan.id}'.",
                details={"plan_id": str(plan.id)},
            ) from exc

        if event_manager is not None:
            event_manager.emit(execution, EventType.EXECUTION_CREATED)

        transition_execution_status(execution, ExecutionStatus.VALIDATING)
        if event_manager is not None:
            event_manager.emit(execution, EventType.EXECUTION_VALIDATION_STARTED)

        transition_execution_status(execution, ExecutionStatus.READY)
        self._audit.record(
            db,
            task_id=execution.task_id,
            level=LogLevel.INFO,
            event_type="execution.created",
            message=f"Created execution '{execution.id}' for validated plan '{plan.id}'.",
            metadata={
                "execution_id": str(execution.id),
                "plan_id": str(plan.id),
                "total_steps": execution.total_steps,
                "dry_run": dry_run,
            },
        )
        db.commit()
        if event_manager is not None:
            event_manager.emit(execution, EventType.EXECUTION_VALIDATION_COMPLETED)
        return self.get_execution(db, execution.id)

    def acquire_run_lock(
        self,
        db: Session,
        execution_id: UUID,
        *,
        allowed_statuses: tuple[ExecutionStatus, ...],
    ) -> str:
        """Atomically claim an execution lock for starting or resuming execution."""
        lock_token = str(uuid4())
        now = utc_now()
        stmt = (
            update(AutomationExecution)
            .where(
                AutomationExecution.id == execution_id,
                AutomationExecution.status.in_([s.value for s in allowed_statuses]),
                AutomationExecution.active_lock_token.is_(None),
            )
            .values(
                status=ExecutionStatus.RUNNING.value,
                active_lock_token=lock_token,
                started_at=func.coalesce(AutomationExecution.started_at, now),
                updated_at=now,
            )
        )
        res = db.execute(stmt)
        if res.rowcount != 1:
            db.rollback()
            existing = db.get(AutomationExecution, execution_id)
            if existing is None:
                raise ExecutionError(
                    ExecutionErrorCode.EXECUTION_NOT_FOUND,
                    f"Execution '{execution_id}' was not found.",
                    details={"execution_id": str(execution_id)},
                )
            if (
                existing.status == ExecutionStatus.RUNNING.value
                or existing.active_lock_token is not None
            ):
                raise ExecutionError(
                    ExecutionErrorCode.PLAN_ALREADY_RUNNING,
                    f"Execution '{execution_id}' is already running.",
                    details={"execution_id": str(execution_id), "status": existing.status},
                )
            raise ExecutionError(
                ExecutionErrorCode.INVALID_EXECUTION_STATE,
                f"Execution '{execution_id}' in state '{existing.status}' cannot be started.",
                details={"execution_id": str(execution_id), "status": existing.status},
            )
        db.commit()
        return lock_token

    def release_run_lock(self, db: Session, execution_id: UUID, lock_token: str) -> None:
        """Release active run lock held by the finishing execution loop."""
        db.execute(
            update(AutomationExecution)
            .where(
                AutomationExecution.id == execution_id,
                AutomationExecution.active_lock_token == lock_token,
            )
            .values(active_lock_token=None, updated_at=utc_now())
        )
        db.commit()

    def refresh_counters(self, execution: AutomationExecution) -> None:
        """Recalculate persisted progress counters accurately from steps."""
        execution.total_steps = len(execution.steps)
        execution.completed_steps = sum(
            1 for s in execution.steps if s.status == ExecutionStepStatus.SUCCEEDED.value
        )
        execution.failed_steps = sum(
            1
            for s in execution.steps
            if s.status in {ExecutionStepStatus.FAILED.value, ExecutionStepStatus.BLOCKED.value}
        )
        execution.skipped_steps = sum(
            1
            for s in execution.steps
            if s.status in {ExecutionStepStatus.SKIPPED.value, ExecutionStepStatus.CANCELLED.value}
        )

    def sync_task_status(self, db: Session, execution: AutomationExecution) -> None:
        """Keep legacy Task status synchronized with execution status safely."""
        task = db.get(Task, execution.task_id)
        if task is None:
            return
        mapping = {
            ExecutionStatus.CREATED.value: TaskStatus.PENDING.value,
            ExecutionStatus.VALIDATING.value: TaskStatus.QUEUED.value,
            ExecutionStatus.READY.value: TaskStatus.QUEUED.value,
            ExecutionStatus.RUNNING.value: TaskStatus.RUNNING.value,
            ExecutionStatus.AWAITING_APPROVAL.value: TaskStatus.AWAITING_APPROVAL.value,
            ExecutionStatus.PAUSED.value: TaskStatus.AWAITING_APPROVAL.value,
            ExecutionStatus.CANCELLING.value: TaskStatus.RUNNING.value,
            ExecutionStatus.COMPLETED.value: TaskStatus.COMPLETED.value,
            ExecutionStatus.CANCELLED.value: TaskStatus.CANCELLED.value,
            ExecutionStatus.FAILED.value: TaskStatus.FAILED.value,
            ExecutionStatus.BLOCKED.value: TaskStatus.FAILED.value,
            ExecutionStatus.PARTIALLY_COMPLETED.value: TaskStatus.FAILED.value,
        }
        task.status = mapping.get(execution.status, task.status)
        if execution.started_at is not None:
            task.started_at = execution.started_at
        if execution.completed_at is not None:
            task.completed_at = execution.completed_at
        task.error_message = execution.error_message
        task.updated_at = utc_now()

    def apply_cancellation_to_unstarted_steps(
        self,
        db: Session,
        execution: AutomationExecution,
        *,
        reason: str | None = None,
    ) -> list[str]:
        """Cancel unstarted steps without ever rolling back already succeeded steps."""
        cancelled_ids: list[str] = []
        note = reason.strip() if reason and reason.strip() else "Execution cancelled by user."
        for step in execution.steps:
            if step.status in {
                ExecutionStepStatus.PENDING.value,
                ExecutionStepStatus.READY.value,
                ExecutionStepStatus.AWAITING_APPROVAL.value,
                ExecutionStepStatus.VALIDATING.value,
            }:
                step.error_code = ExecutionErrorCode.EXECUTION_CANCELLED.value
                step.error_message = note
                transition_step_status(step, ExecutionStepStatus.CANCELLED)
                task_step = db.get(TaskStep, step.task_step_id)
                if task_step is not None:
                    task_step.status = TaskStepStatus.CANCELLED.value
                    task_step.completed_at = step.completed_at
                    task_step.error_message = note
                cancelled_ids.append(step.step_id)
        self.refresh_counters(execution)
        return cancelled_ids

    def prepare_safe_retry(
        self,
        db: Session,
        execution: AutomationExecution,
        *,
        step_ids: list[str] | None = None,
    ) -> list[AutomationExecutionStep]:
        """Validate retry safety and reset eligible non-destructive failed steps."""
        if execution.status not in {
            ExecutionStatus.FAILED.value,
            ExecutionStatus.PARTIALLY_COMPLETED.value,
        }:
            raise ExecutionError(
                ExecutionErrorCode.RETRY_NOT_ALLOWED,
                f"Execution in status '{execution.status}' cannot be retried.",
                details={"execution_id": str(execution.id), "status": execution.status},
            )

        requested_set = set(step_ids) if step_ids else None
        candidates = [
            step
            for step in execution.steps
            if step.status == ExecutionStepStatus.FAILED.value
            and (requested_set is None or step.step_id in requested_set)
        ]

        if not candidates:
            raise ExecutionError(
                ExecutionErrorCode.RETRY_NOT_ALLOWED,
                "No failed steps are eligible for retry.",
                details={"execution_id": str(execution.id)},
            )

        for step in candidates:
            params = dict(step.resolved_parameters or step.raw_parameters or {})
            destructive = bool(step.is_destructive) or is_step_destructive(
                step.tool_name,
                params,
                risk_level=RiskLevel(step.risk_level),
            )
            if destructive or step.requires_approval or step.approval_consumed:
                raise ExecutionError(
                    ExecutionErrorCode.RETRY_NOT_ALLOWED,
                    f"Step '{step.step_id}' ({step.tool_name}) is destructive or requires approval and cannot be automatically retried.",
                    details={"step_id": step.step_id, "tool_name": step.tool_name},
                )
            if step.error_code == ExecutionErrorCode.POLICY_BLOCKED.value:
                raise ExecutionError(
                    ExecutionErrorCode.RETRY_NOT_ALLOWED,
                    f"Step '{step.step_id}' was policy-blocked and cannot be retried.",
                    details={"step_id": step.step_id},
                )

        for step in candidates:
            step.retry_count += 1
            step.error_code = None
            step.error_message = None
            step.result_summary = None
            step.completed_at = None
            transition_step_status(step, ExecutionStepStatus.READY)
            task_step = db.get(TaskStep, step.task_step_id)
            if task_step is not None:
                task_step.status = TaskStepStatus.PENDING.value
                task_step.error_message = None
                task_step.completed_at = None

        transition_execution_status(execution, ExecutionStatus.VALIDATING)
        transition_execution_status(execution, ExecutionStatus.READY)
        execution.completed_at = None
        execution.error_message = None
        self.refresh_counters(execution)
        self.sync_task_status(db, execution)
        self._audit.record(
            db,
            task_id=execution.task_id,
            level=LogLevel.INFO,
            event_type="execution.retry_prepared",
            message=f"Prepared safe retry for step(s): {[s.step_id for s in candidates]}.",
            metadata={
                "execution_id": str(execution.id),
                "step_ids": [s.step_id for s in candidates],
            },
        )
        db.commit()
        return candidates

    def recover_interrupted_executions(self, db: Session) -> list[AutomationExecution]:
        """Reconcile executions left mid-flight during an unexpected shutdown."""
        stmt = (
            select(AutomationExecution)
            .options(selectinload(AutomationExecution.steps))
            .where(
                AutomationExecution.status.in_(_RECOVERABLE_ACTIVE_STATUSES)
                | AutomationExecution.active_lock_token.is_not(None)
            )
        )
        interrupted = list(db.scalars(stmt).all())
        if not interrupted:
            return []

        now = utc_now()
        for execution in interrupted:
            was_cancelling = execution.status == ExecutionStatus.CANCELLING.value
            execution.active_lock_token = None
            execution.current_step_id = None

            for step in execution.steps:
                if step.status in {
                    ExecutionStepStatus.RUNNING.value,
                    ExecutionStepStatus.VALIDATING.value,
                }:
                    step.error_code = ExecutionErrorCode.EXECUTION_INTERRUPTED.value
                    step.error_message = "Step interrupted by application shutdown before completion."
                    step.result_summary = step.error_message
                    transition_step_status(step, ExecutionStepStatus.FAILED, now=now)
                    task_step = db.get(TaskStep, step.task_step_id)
                    if task_step is not None:
                        task_step.status = TaskStepStatus.FAILED.value
                        task_step.error_message = step.error_message
                        task_step.completed_at = now
                elif was_cancelling and step.status in {
                    ExecutionStepStatus.PENDING.value,
                    ExecutionStepStatus.READY.value,
                    ExecutionStepStatus.AWAITING_APPROVAL.value,
                }:
                    step.error_code = ExecutionErrorCode.EXECUTION_CANCELLED.value
                    step.error_message = "Cancelled during startup recovery."
                    transition_step_status(step, ExecutionStepStatus.CANCELLED, now=now)
                    task_step = db.get(TaskStep, step.task_step_id)
                    if task_step is not None:
                        task_step.status = TaskStepStatus.CANCELLED.value
                        task_step.error_message = step.error_message
                        task_step.completed_at = now

            self.refresh_counters(execution)
            if was_cancelling:
                target_status = ExecutionStatus.CANCELLED
                note = "Execution interrupted while cancelling and marked CANCELLED on startup."
            elif execution.completed_steps > 0:
                target_status = ExecutionStatus.PARTIALLY_COMPLETED
                note = (
                    "Execution interrupted during application shutdown; completed steps preserved "
                    "without automatically re-running unverified operations."
                )
            else:
                target_status = ExecutionStatus.FAILED
                note = (
                    "Execution interrupted during application shutdown; review logs before retrying "
                    "eligible non-destructive steps."
                )

            if execution.status == ExecutionStatus.CREATED.value:
                transition_execution_status(execution, ExecutionStatus.VALIDATING, now=now)
            if execution.status == ExecutionStatus.VALIDATING.value:
                transition_execution_status(execution, ExecutionStatus.FAILED, now=now)
            else:
                transition_execution_status(execution, target_status, now=now)

            execution.recovery_note = note
            if not execution.error_message:
                execution.error_message = note
            self.sync_task_status(db, execution)
            self._audit.record(
                db,
                task_id=execution.task_id,
                level=LogLevel.WARNING,
                event_type="execution.interrupted_recovered",
                message=note,
                metadata={
                    "execution_id": str(execution.id),
                    "plan_id": str(execution.plan_id),
                    "recovered_status": execution.status,
                    "completed_steps": execution.completed_steps,
                    "failed_steps": execution.failed_steps,
                },
            )

        db.commit()
        return interrupted

    def delete_terminal_execution(self, db: Session, execution_id: UUID) -> UUID:
        """Delete a completed/failed/cancelled/blocked execution while retaining audit logs & tasks."""
        execution = self.get_execution(db, execution_id)
        allowed_terminal = {
            ExecutionStatus.COMPLETED.value,
            ExecutionStatus.PARTIALLY_COMPLETED.value,
            ExecutionStatus.FAILED.value,
            ExecutionStatus.BLOCKED.value,
            ExecutionStatus.CANCELLED.value,
        }
        if execution.status not in allowed_terminal:
            raise ExecutionError(
                ExecutionErrorCode.INVALID_EXECUTION_STATE,
                f"Execution '{execution_id}' in state '{execution.status}' cannot be deleted until finished or cancelled.",
                details={"execution_id": str(execution_id), "status": execution.status},
            )
        deleted_id = execution.id
        db.delete(execution)
        db.commit()
        return deleted_id
