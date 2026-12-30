"""Top-level AutomationEngine orchestrating validated plan executions end-to-end."""

import logging
from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from app.automation.exceptions import ExecutionError
from app.automation.execution_cancellation import ExecutionCancellationRegistry
from app.automation.execution_context import SafeExecutionContext
from app.automation.execution_events import ExecutionEventManager
from app.automation.execution_manager import ExecutionManager
from app.automation.execution_scheduler import ExecutionScheduler
from app.automation.execution_state import (
    transition_execution_status,
    transition_step_status,
)
from app.automation.execution_validator import ExecutionValidator
from app.automation.step_executor import StepExecutor
from app.core.config import Settings
from app.core.constants import (
    ExecutionErrorCode,
    ExecutionStatus,
    ExecutionStepStatus,
    LogLevel,
    TaskStepStatus,
)
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.automation_execution import AutomationExecution
from app.models.task_step import TaskStep
from app.security.audit_manager import AuditManager
from app.security.permission_manager import PermissionManager
from app.tools.registry import ToolRegistry


class AutomationEngine:
    """Deterministic automation execution coordinator enforcing Phase 3.1 security boundaries."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        permission_manager: PermissionManager,
        settings: Settings,
        event_manager: EventManager | None = None,
        audit_manager: AuditManager | None = None,
    ) -> None:
        self._registry = tool_registry
        self._permissions = permission_manager
        self._settings = settings
        self._raw_event_manager = event_manager
        self._audit = audit_manager or AuditManager()
        self._cancellations = ExecutionCancellationRegistry()
        self._validator = ExecutionValidator(
            tool_registry=tool_registry,
            permission_manager=permission_manager,
            allowed_roots=settings.resolved_allowed_filesystem_roots,
        )
        self._scheduler = ExecutionScheduler()
        self._manager = ExecutionManager(
            validator=self._validator,
            cancellation_registry=self._cancellations,
            audit_manager=self._audit,
        )
        self._step_executor = StepExecutor(
            tool_registry=tool_registry,
            permission_manager=permission_manager,
            validator=self._validator,
            audit_manager=self._audit,
            raw_event_manager=event_manager,
        )
        self._events = ExecutionEventManager(event_manager)
        self._terminal_hooks: list[Callable[[Session, AutomationExecution], None]] = []

    def register_terminal_hook(
        self,
        hook: Callable[[Session, AutomationExecution], None],
    ) -> None:
        """Register a non-blocking callback invoked when an execution reaches terminal state."""
        self._terminal_hooks.append(hook)

    @property
    def manager(self) -> ExecutionManager:
        return self._manager

    @property
    def validator(self) -> ExecutionValidator:
        return self._validator

    def recover_interrupted_executions(self, db: Session) -> list[AutomationExecution]:
        """Reconcile any interrupted executions safely on application startup."""
        return self._manager.recover_interrupted_executions(db)

    async def create_execution(
        self,
        db: Session,
        *,
        plan_id: UUID,
        dry_run: bool = False,
        auto_start: bool = True,
        approval_ids: dict[str, UUID] | None = None,
        request_id: str | None = None,
    ) -> AutomationExecution:
        """Create an execution for a validated plan and optionally run eligible steps."""
        execution = self._manager.create_execution(
            db,
            plan_id=plan_id,
            dry_run=dry_run,
            approval_ids=approval_ids,
            request_id=request_id,
            event_manager=self._events,
        )
        if not auto_start:
            return execution
        return await self.run_execution(
            db,
            execution.id,
            approval_ids=approval_ids,
            request_id=request_id,
        )

    async def resume_execution(
        self,
        db: Session,
        execution_id: UUID,
        *,
        approval_ids: dict[str, UUID] | None = None,
        request_id: str | None = None,
    ) -> AutomationExecution:
        """Start or resume an execution currently in READY, PAUSED, or AWAITING_APPROVAL."""
        return await self.run_execution(
            db,
            execution_id,
            approval_ids=approval_ids,
            request_id=request_id,
        )

    async def retry_execution(
        self,
        db: Session,
        execution_id: UUID,
        *,
        step_ids: list[str] | None = None,
        request_id: str | None = None,
    ) -> AutomationExecution:
        """Retry explicitly eligible non-destructive failed steps."""
        execution = self._manager.get_execution(db, execution_id)
        self._manager.prepare_safe_retry(db, execution, step_ids=step_ids)
        return await self.run_execution(db, execution.id, request_id=request_id)

    async def cancel_execution(
        self,
        db: Session,
        execution_id: UUID,
        *,
        reason: str | None = None,
    ) -> AutomationExecution:
        """Request cooperative cancellation and stop unstarted steps immediately when idle."""
        execution = self._manager.get_execution(db, execution_id)
        if execution.status in {
            ExecutionStatus.COMPLETED.value,
            ExecutionStatus.CANCELLED.value,
            ExecutionStatus.BLOCKED.value,
        }:
            raise ExecutionError(
                ExecutionErrorCode.INVALID_EXECUTION_STATE,
                f"Execution '{execution_id}' in state '{execution.status}' cannot be cancelled.",
                details={"execution_id": str(execution_id), "status": execution.status},
            )

        self._cancellations.request_cancel(execution_id)
        self._events.emit(
            execution,
            EventType.EXECUTION_CANCELLATION_REQUESTED,
            {"reason": reason},
        )

        # If actively running inside run_execution, signal cancellation; run_execution will finalize
        # safely once the current tool call finishes without claiming fake rollback.
        if execution.status == ExecutionStatus.RUNNING.value and execution.active_lock_token:
            transition_execution_status(execution, ExecutionStatus.CANCELLING)
            self._audit.record(
                db,
                task_id=execution.task_id,
                level=LogLevel.INFO,
                event_type="execution.cancellation_requested",
                message=reason or "Cancellation requested for running execution.",
                metadata={"execution_id": str(execution.id)},
            )
            db.commit()
            return self._manager.get_execution(db, execution.id)

        self._manager.apply_cancellation_to_unstarted_steps(db, execution, reason=reason)
        transition_execution_status(execution, ExecutionStatus.CANCELLED)
        execution.current_step_id = None
        execution.error_message = reason or "Execution cancelled."
        self._manager.sync_task_status(db, execution)
        self._audit.record(
            db,
            task_id=execution.task_id,
            level=LogLevel.INFO,
            event_type="execution.cancelled",
            message=execution.error_message,
            metadata={
                "execution_id": str(execution.id),
                "completed_steps": execution.completed_steps,
                "skipped_steps": execution.skipped_steps,
            },
        )
        db.commit()
        self._events.emit(execution, EventType.EXECUTION_CANCELLED)
        return self._manager.get_execution(db, execution.id)

    async def run_execution(
        self,
        db: Session,
        execution_id: UUID,
        *,
        approval_ids: dict[str, UUID] | None = None,
        request_id: str | None = None,
    ) -> AutomationExecution:
        """Execute eligible plan steps sequentially inside the atomic execution lock."""
        allowed_start_states = (
            ExecutionStatus.READY,
            ExecutionStatus.AWAITING_APPROVAL,
            ExecutionStatus.PAUSED,
        )
        lock_token = self._manager.acquire_run_lock(
            db,
            execution_id,
            allowed_statuses=allowed_start_states,
        )
        cancel_token = self._cancellations.register(execution_id)

        try:
            execution = self._manager.get_execution(db, execution_id)
            self._scheduler.validate_dependencies(execution.steps)
            self._manager.sync_task_status(db, execution)
            db.commit()

            self._events.emit(execution, EventType.EXECUTION_STARTED)

            context = SafeExecutionContext(
                execution_id=execution.id,
                plan_id=execution.plan_id,
                task_id=execution.task_id,
                conversation_id=execution.conversation_id,
                request_id=request_id or execution.request_id,
                allowed_roots=self._settings.resolved_allowed_filesystem_roots,
                dry_run=execution.dry_run,
                cancellation_token=cancel_token,
            )

            paused_for_approval = False
            while True:
                db.expire_all()
                execution = self._manager.get_execution(db, execution_id)
                if (
                    cancel_token.is_set()
                    or execution.status == ExecutionStatus.CANCELLING.value
                ):
                    self._manager.apply_cancellation_to_unstarted_steps(db, execution)
                    break

                # Mark any step whose prerequisite failed/blocked/skipped/cancelled as SKIPPED
                blocked_dependents = self._scheduler.find_steps_with_failed_dependencies(
                    execution.steps
                )
                for dep_step, bad_deps in blocked_dependents:
                    dep_step.error_code = ExecutionErrorCode.DEPENDENCY_FAILED.value
                    dep_step.error_message = (
                        f"Skipped because prerequisite step(s) {bad_deps} did not succeed."
                    )
                    dep_step.result_summary = dep_step.error_message
                    transition_step_status(dep_step, ExecutionStepStatus.SKIPPED)
                    task_step = db.get(TaskStep, dep_step.task_step_id)
                    if task_step is not None:
                        task_step.status = TaskStepStatus.SKIPPED.value
                        task_step.error_message = dep_step.error_message
                        task_step.completed_at = dep_step.completed_at
                    self._audit.record(
                        db,
                        task_id=execution.task_id,
                        task_step_id=dep_step.task_step_id,
                        level=LogLevel.INFO,
                        event_type="execution.step_skipped",
                        message=dep_step.error_message,
                        metadata={
                            "execution_id": str(execution.id),
                            "step_id": dep_step.step_id,
                            "failed_dependencies": bad_deps,
                        },
                    )
                    self._manager.refresh_counters(execution)
                    db.commit()
                    self._events.emit(
                        execution,
                        EventType.EXECUTION_STEP_SKIPPED,
                        {"step_id": dep_step.step_id, "failed_dependencies": bad_deps},
                    )

                next_step = self._scheduler.next_eligible_step(execution.steps)
                if next_step is None:
                    break

                prereq_outputs = self._scheduler.build_prerequisite_outputs(
                    execution.steps,
                    next_step,
                )
                approval_override = (approval_ids or {}).get(next_step.step_id)
                outcome = await self._step_executor.execute_step(
                    db,
                    execution,
                    next_step,
                    prerequisite_outputs=prereq_outputs,
                    context=context,
                    approval_id_override=approval_override,
                    step_timeout_seconds=self._settings.execution_step_timeout_seconds,
                    event_manager=self._events,
                )

                execution = self._manager.get_execution(db, execution_id)
                self._manager.refresh_counters(execution)
                db.commit()
                self._events.emit(execution, EventType.EXECUTION_PROGRESS_UPDATED)

                if outcome.status == ExecutionStepStatus.AWAITING_APPROVAL:
                    paused_for_approval = True
                    transition_execution_status(execution, ExecutionStatus.AWAITING_APPROVAL)
                    self._manager.sync_task_status(db, execution)
                    db.commit()
                    self._events.emit(
                        execution,
                        EventType.EXECUTION_AWAITING_APPROVAL,
                        {
                            "step_id": next_step.step_id,
                            "approval_id": str(outcome.approval_id)
                            if outcome.approval_id
                            else None,
                        },
                    )
                    break

                if cancel_token.is_set():
                    self._manager.apply_cancellation_to_unstarted_steps(db, execution)
                    break

            if not paused_for_approval:
                execution = self._manager.get_execution(db, execution_id)
                self._manager.refresh_counters(execution)
                final_status = self._scheduler.summarize_final_status(
                    execution.steps,
                    cancellation_requested=cancel_token.is_set()
                    or execution.status == ExecutionStatus.CANCELLING.value,
                )
                transition_execution_status(execution, final_status)
                execution.current_step_id = None
                if final_status in {
                    ExecutionStatus.FAILED,
                    ExecutionStatus.BLOCKED,
                    ExecutionStatus.PARTIALLY_COMPLETED,
                }:
                    failed_msgs = [
                        s.error_message
                        for s in execution.steps
                        if s.error_message
                        and s.status
                        in {
                            ExecutionStepStatus.FAILED.value,
                            ExecutionStepStatus.BLOCKED.value,
                        }
                    ]
                    if failed_msgs:
                        execution.error_message = failed_msgs[0]

                self._manager.sync_task_status(db, execution)
                db.commit()

                terminal_event = {
                    ExecutionStatus.COMPLETED: EventType.EXECUTION_COMPLETED,
                    ExecutionStatus.PARTIALLY_COMPLETED: EventType.EXECUTION_PARTIALLY_COMPLETED,
                    ExecutionStatus.FAILED: EventType.EXECUTION_FAILED,
                    ExecutionStatus.BLOCKED: EventType.EXECUTION_BLOCKED,
                    ExecutionStatus.CANCELLED: EventType.EXECUTION_CANCELLED,
                }.get(final_status, EventType.EXECUTION_FAILED)

                self._audit.record(
                    db,
                    task_id=execution.task_id,
                    level=(
                        LogLevel.INFO
                        if final_status == ExecutionStatus.COMPLETED
                        else LogLevel.WARNING
                    ),
                    event_type=terminal_event.value,
                    message=f"Execution '{execution.id}' finished with status '{final_status.value}'.",
                    metadata={
                        "execution_id": str(execution.id),
                        "plan_id": str(execution.plan_id),
                        "completed_steps": execution.completed_steps,
                        "failed_steps": execution.failed_steps,
                        "skipped_steps": execution.skipped_steps,
                    },
                )
                db.commit()
                self._events.emit(execution, terminal_event)
                if final_status in {
                    ExecutionStatus.COMPLETED,
                    ExecutionStatus.PARTIALLY_COMPLETED,
                    ExecutionStatus.FAILED,
                }:
                    terminal_exec = self._manager.get_execution(db, execution_id)
                    for hook in self._terminal_hooks:
                        try:
                            hook(db, terminal_exec)
                        except Exception:
                            logging.getLogger(__name__).exception(
                                "Post-execution intelligence hook failed cleanly for execution '%s'",
                                execution_id,
                            )

            return self._manager.get_execution(db, execution_id)
        finally:
            self._manager.release_run_lock(db, execution_id, lock_token)
            self._cancellations.clear(execution_id)
