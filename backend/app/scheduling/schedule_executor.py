"""Secure AutomationEngine-backed schedule executor (never bypasses ToolRegistry)."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.automation.engine import AutomationEngine
from app.core.config import Settings
from app.core.constants import (
    AIPlanStatus,
    ApprovalStatus,
    ConversationStatus,
    ExecutionStatus,
    LogLevel,
    OrchestrationIntent,
    PlanComplexity,
    ScheduleApprovalPolicy,
    ScheduleExecutionStatus,
    SchedulerErrorCode,
    ScheduleStatus,
    TriggerType,
)
from app.core.security import sanitize_payload_for_audit
from app.events.event_types import EventType
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.approval import Approval
from app.models.automation_execution import AutomationExecution
from app.models.conversation import Conversation
from app.models.schedule import Schedule, ScheduleExecution
from app.scheduling.exceptions import SchedulerError
from app.scheduling.schedule_events import ScheduleEventPublisher
from app.scheduling.schedule_policy import SchedulePolicyEngine
from app.scheduling.schedule_validator import ScheduleValidator
from app.scheduling.trigger_manager import TriggerManager
from app.security.audit_manager import AuditManager
from app.utils.datetime_utils import utc_now

_EXECUTION_STATUS_TO_SCHEDULE_STATUS: dict[str, ScheduleExecutionStatus] = {
    ExecutionStatus.CREATED.value: ScheduleExecutionStatus.CLAIMED,
    ExecutionStatus.VALIDATING.value: ScheduleExecutionStatus.CLAIMED,
    ExecutionStatus.READY.value: ScheduleExecutionStatus.CLAIMED,
    ExecutionStatus.RUNNING.value: ScheduleExecutionStatus.RUNNING,
    ExecutionStatus.PAUSED.value: ScheduleExecutionStatus.AWAITING_APPROVAL,
    ExecutionStatus.AWAITING_APPROVAL.value: ScheduleExecutionStatus.AWAITING_APPROVAL,
    ExecutionStatus.COMPLETED.value: ScheduleExecutionStatus.COMPLETED,
    ExecutionStatus.PARTIALLY_COMPLETED.value: ScheduleExecutionStatus.PARTIALLY_COMPLETED,
    ExecutionStatus.FAILED.value: ScheduleExecutionStatus.FAILED,
    ExecutionStatus.BLOCKED.value: ScheduleExecutionStatus.BLOCKED,
    ExecutionStatus.CANCELLING.value: ScheduleExecutionStatus.CANCELLED,
    ExecutionStatus.CANCELLED.value: ScheduleExecutionStatus.CANCELLED,
}


def sync_schedule_execution_from_automation(
    db: Session,
    execution_id: UUID,
    *,
    events: ScheduleEventPublisher | None = None,
) -> ScheduleExecution | None:
    """Propagate terminal/approval AutomationExecution state updates to ScheduleExecution & Schedule."""
    sched_exec = db.scalar(
        select(ScheduleExecution).where(ScheduleExecution.execution_id == execution_id)
    )
    if sched_exec is None:
        return None

    execution = db.get(AutomationExecution, execution_id)
    if execution is None:
        return sched_exec

    mapped = _EXECUTION_STATUS_TO_SCHEDULE_STATUS.get(
        execution.status,
        ScheduleExecutionStatus.FAILED,
    )
    previous_status = sched_exec.execution_status
    if previous_status == mapped.value and execution.completed_at is None:
        return sched_exec

    sched_exec.execution_status = mapped.value
    sched_exec.error_information = execution.error_message
    sched_exec.result_summary = (
        f"Execution status: {execution.status} ({execution.completed_steps}/{execution.total_steps} steps)."
        if not sched_exec.result_summary or execution.status != ExecutionStatus.AWAITING_APPROVAL.value
        else sched_exec.result_summary
    )
    if execution.completed_at is not None:
        sched_exec.completion_time = execution.completed_at
    elif mapped in {
        ScheduleExecutionStatus.COMPLETED,
        ScheduleExecutionStatus.PARTIALLY_COMPLETED,
        ScheduleExecutionStatus.FAILED,
        ScheduleExecutionStatus.BLOCKED,
        ScheduleExecutionStatus.CANCELLED,
    }:
        sched_exec.completion_time = utc_now()

    if sched_exec.schedule_id is not None:
        schedule = db.get(Schedule, sched_exec.schedule_id)
        if schedule is not None:
            if mapped in {
                ScheduleExecutionStatus.COMPLETED,
                ScheduleExecutionStatus.PARTIALLY_COMPLETED,
            }:
                schedule.last_error = None
                if TriggerType(schedule.trigger_type) == TriggerType.DATE:
                    schedule.status = ScheduleStatus.COMPLETED.value
                    schedule.enabled = False
                    schedule.next_run_at = None
            elif mapped in {ScheduleExecutionStatus.FAILED, ScheduleExecutionStatus.BLOCKED}:
                schedule.last_error = execution.error_message

    db.commit()

    if events is not None and previous_status != mapped.value:
        if mapped == ScheduleExecutionStatus.AWAITING_APPROVAL:
            events.emit(
                EventType.SCHEDULE_APPROVAL_REQUIRED,
                {
                    "schedule_id": str(sched_exec.schedule_id) if sched_exec.schedule_id else None,
                    "schedule_name": sched_exec.schedule_name,
                    "schedule_execution_id": str(sched_exec.id),
                    "execution_id": str(execution.id),
                },
            )
        elif mapped in {
            ScheduleExecutionStatus.COMPLETED,
            ScheduleExecutionStatus.PARTIALLY_COMPLETED,
        }:
            events.emit(
                EventType.SCHEDULE_EXECUTION_COMPLETED,
                {
                    "schedule_id": str(sched_exec.schedule_id) if sched_exec.schedule_id else None,
                    "schedule_name": sched_exec.schedule_name,
                    "schedule_execution_id": str(sched_exec.id),
                    "execution_id": str(execution.id),
                    "status": mapped.value,
                },
            )
        elif mapped in {ScheduleExecutionStatus.FAILED, ScheduleExecutionStatus.BLOCKED}:
            events.emit(
                EventType.SCHEDULE_EXECUTION_FAILED,
                {
                    "schedule_id": str(sched_exec.schedule_id) if sched_exec.schedule_id else None,
                    "schedule_name": sched_exec.schedule_name,
                    "schedule_execution_id": str(sched_exec.id),
                    "execution_id": str(execution.id),
                    "error": execution.error_message,
                },
            )
    return sched_exec


class ScheduleExecutor:
    """Coordinate occurrence claiming, revalidation, AutomationEngine execution, and safe retries."""

    def __init__(
        self,
        *,
        automation_engine: AutomationEngine,
        validator: ScheduleValidator,
        trigger_manager: TriggerManager,
        policy: SchedulePolicyEngine,
        settings: Settings,
        events: ScheduleEventPublisher | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._engine = automation_engine
        self._validator = validator
        self._triggers = trigger_manager
        self._policy = policy
        self._settings = settings
        self._events = events or ScheduleEventPublisher()
        self._audit = AuditManager()
        self._sleep = sleep_fn

    def _ensure_snapshot(self, db: Session, schedule: Schedule) -> dict[str, Any]:
        if schedule.plan_snapshot:
            return dict(schedule.plan_snapshot)
        if schedule.plan_id is not None:
            snapshot, _, _ = self._validator.build_and_validate_snapshot_from_plan(
                db, schedule.plan_id
            )
            schedule.plan_snapshot = snapshot
            db.commit()
            return snapshot
        if schedule.workflow_id is not None:
            snapshot, _, _ = self._validator.build_and_validate_snapshot_from_workflow(
                db, schedule.workflow_id
            )
            schedule.plan_snapshot = snapshot
            db.commit()
            return snapshot
        raise SchedulerError(
            SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
            f"Schedule '{schedule.name}' has no bound automation plan or workflow.",
        )

    def _ensure_execution_conversation(
        self,
        db: Session,
        raw_conversation_id: str | None,
    ) -> UUID:
        if raw_conversation_id:
            try:
                conv_uuid = UUID(raw_conversation_id)
                existing = db.get(Conversation, conv_uuid)
                if existing is not None:
                    return existing.id
            except ValueError:
                pass

        system_conv = db.scalar(
            select(Conversation).where(Conversation.title == "Scheduled Automations").limit(1)
        )
        if system_conv is not None:
            return system_conv.id

        created = Conversation(
            title="Scheduled Automations",
            status=ConversationStatus.ACTIVE.value,
        )
        db.add(created)
        db.flush()
        return created.id

    def _create_occurrence_plan(
        self,
        db: Session,
        schedule: Schedule,
        snapshot: dict[str, Any],
        *,
        validated_steps: list[dict[str, Any]],
        has_approval: bool,
        scheduled_time: datetime,
    ) -> AIPlan:
        """Clone a fresh 1:1 validated AIPlan for this scheduled occurrence."""
        now = utc_now()
        conversation_id = self._ensure_execution_conversation(
            db, snapshot.get("conversation_id")
        )
        intent_value = str(snapshot.get("intent") or OrchestrationIntent.MULTI_STEP_TASK.value)
        try:
            OrchestrationIntent(intent_value)
        except ValueError:
            intent_value = OrchestrationIntent.MULTI_STEP_TASK.value

        complexity_value = str(snapshot.get("estimated_complexity") or PlanComplexity.LOW.value)
        try:
            PlanComplexity(complexity_value)
        except ValueError:
            complexity_value = PlanComplexity.LOW.value

        plan_status = (
            AIPlanStatus.AWAITING_APPROVAL.value
            if has_approval
            else AIPlanStatus.VALIDATED.value
        )
        plan = AIPlan(
            conversation_id=conversation_id,
            intent=intent_value,
            confidence=float(snapshot.get("confidence") or 1.0),
            user_request=str(snapshot.get("user_request") or schedule.description or schedule.name),
            summary=f"[Scheduled: {schedule.name}] {snapshot.get('summary') or schedule.name}"[:500],
            user_explanation=str(
                snapshot.get("user_explanation")
                or f"Scheduled occurrence for '{schedule.name}' at {scheduled_time.isoformat()}."
            ),
            status=plan_status,
            estimated_complexity=complexity_value,
            requires_clarification=False,
            clarification_question=None,
            collected_parameters=None,
            missing_parameters=None,
            validation_errors=None,
            provider_id=snapshot.get("provider_id"),
            model_id=snapshot.get("model_id"),
            is_validated=True,
            created_at=now,
            updated_at=now,
        )
        for step in validated_steps:
            safe_params = sanitize_payload_for_audit(dict(step.get("parameters") or {}))
            plan.steps.append(
                AIPlanStep(
                    step_id=str(step["step_id"]),
                    sequence=int(step["sequence"]),
                    tool_name=str(step["tool_name"]),
                    description=str(step["description"]),
                    parameters=safe_params if isinstance(safe_params, dict) else {},
                    depends_on=[str(dep) for dep in (step.get("depends_on") or [])],
                    risk_level=str(step["risk_level"]),
                    policy_decision=str(step["policy_decision"]),
                    requires_approval=bool(step["requires_approval"]),
                    policy_reason=step.get("policy_reason"),
                    validation_status="valid",
                    created_at=now,
                )
            )
        db.add(plan)
        db.flush()
        return plan

    def _claim_occurrence(
        self,
        db: Session,
        schedule: Schedule,
        *,
        scheduled_time: datetime,
        claim_key: str,
        is_misfire: bool,
        recovery_reason: str | None,
    ) -> ScheduleExecution | None:
        sched_exec = ScheduleExecution(
            schedule_id=schedule.id,
            schedule_name=schedule.name,
            claim_key=claim_key,
            scheduled_time=scheduled_time.astimezone(UTC),
            actual_start_time=utc_now(),
            execution_status=ScheduleExecutionStatus.CLAIMED.value,
            retry_count=0,
            is_misfire=is_misfire,
            recovery_reason=recovery_reason[:160] if recovery_reason else None,
        )
        db.add(sched_exec)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return None
        db.refresh(sched_exec)
        return sched_exec

    def _advance_next_run_if_recurring(self, db: Session, schedule: Schedule, *, after: datetime) -> None:
        t_type = TriggerType(schedule.trigger_type)
        if t_type == TriggerType.DATE:
            schedule.next_run_at = None
            db.commit()
            return

        from app.core.constants import DSTResolutionPolicy

        dst = DSTResolutionPolicy(schedule.dst_policy)
        trigger, _, tz = self._triggers.normalize_and_build_trigger(
            trigger_type=t_type,
            trigger_configuration=dict(schedule.trigger_configuration or {}),
            timezone_name=schedule.timezone,
            dst_policy=dst,
            now=after,
        )
        upcoming = self._triggers.compute_upcoming_runs(
            trigger,
            tz=tz,
            dst_policy=dst,
            after=after + timedelta(seconds=1),
            count=1,
        )
        schedule.next_run_at = upcoming[0] if upcoming else None
        if schedule.next_run_at is None:
            schedule.status = ScheduleStatus.COMPLETED.value
            schedule.enabled = False
        db.commit()

    def _apply_approval_expiration(self, db: Session, execution: AutomationExecution) -> None:
        if execution.task_id is None:
            return
        ttl_seconds = max(60, int(self._settings.scheduler_approval_expiration_seconds))
        expires_at = utc_now() + timedelta(seconds=ttl_seconds)
        pending_approvals = list(
            db.scalars(
                select(Approval).where(
                    Approval.task_id == execution.task_id,
                    Approval.status == ApprovalStatus.PENDING.value,
                )
            ).all()
        )
        for approval in pending_approvals:
            if approval.expires_at is None:
                approval.expires_at = expires_at
        db.commit()

    async def execute_schedule_occurrence(
        self,
        db: Session,
        schedule_id: UUID,
        *,
        scheduled_time: datetime | None = None,
        is_misfire: bool = False,
        recovery_reason: str | None = None,
        advance_next_run: bool = True,
        allow_when_paused_manual: bool = False,
        custom_claim_suffix: str | None = None,
    ) -> ScheduleExecution | None:
        """Execute one claimed occurrence through AutomationEngine -> StepExecutor -> ToolRegistry."""
        schedule = db.scalar(
            select(Schedule)
            .options(selectinload(Schedule.workflow))
            .where(Schedule.id == schedule_id)
        )
        if schedule is None:
            return None
        if not allow_when_paused_manual and (
            schedule.status != ScheduleStatus.ACTIVE.value or not schedule.enabled
        ):
            return None

        target_time = (scheduled_time or utc_now()).astimezone(UTC)
        claim_key = f"{schedule.id}:{int(target_time.timestamp())}"
        if custom_claim_suffix:
            claim_key = f"{claim_key}:{custom_claim_suffix}"

        sched_exec = self._claim_occurrence(
            db,
            schedule,
            scheduled_time=target_time,
            claim_key=claim_key,
            is_misfire=is_misfire,
            recovery_reason=recovery_reason,
        )
        if sched_exec is None:
            return None

        if advance_next_run and not custom_claim_suffix:
            self._advance_next_run_if_recurring(db, schedule, after=target_time)

        # Re-read live schedule reference
        schedule = db.get(Schedule, schedule_id)
        assert schedule is not None

        try:
            snapshot = self._ensure_snapshot(db, schedule)
            validated_steps, has_approval, is_destructive = self._validator.validate_snapshot_live(
                db, snapshot
            )
        except SchedulerError as exc:
            sched_exec.execution_status = ScheduleExecutionStatus.BLOCKED.value
            sched_exec.error_information = exc.message
            sched_exec.completion_time = utc_now()
            schedule.last_error = exc.message
            db.commit()
            self._events.emit(
                EventType.SCHEDULE_EXECUTION_FAILED,
                {
                    "schedule_id": str(schedule.id),
                    "schedule_name": schedule.name,
                    "schedule_execution_id": str(sched_exec.id),
                    "error": exc.message,
                },
            )
            return sched_exec

        # Enforce approval_policy before invoking AutomationEngine
        approval_policy = ScheduleApprovalPolicy(schedule.approval_policy)
        if has_approval and approval_policy == ScheduleApprovalPolicy.SKIP_IF_APPROVAL_REQUIRED:
            reason = (
                "Occurrence skipped because plan requires approval and approval_policy "
                "is set to SKIP_IF_APPROVAL_REQUIRED."
            )
            sched_exec.execution_status = ScheduleExecutionStatus.SKIPPED.value
            sched_exec.completion_time = utc_now()
            sched_exec.result_summary = reason
            schedule.last_run_at = sched_exec.actual_start_time
            if TriggerType(schedule.trigger_type) == TriggerType.DATE:
                schedule.status = ScheduleStatus.COMPLETED.value
                schedule.enabled = False
                schedule.next_run_at = None
            db.commit()
            self._events.emit(
                EventType.SCHEDULE_EXECUTION_SKIPPED,
                {
                    "schedule_id": str(schedule.id),
                    "schedule_name": schedule.name,
                    "schedule_execution_id": str(sched_exec.id),
                    "reason": reason,
                },
            )
            return sched_exec

        occ_plan = self._create_occurrence_plan(
            db,
            schedule,
            snapshot,
            validated_steps=validated_steps,
            has_approval=has_approval,
            scheduled_time=target_time,
        )
        sched_exec.plan_id = occ_plan.id
        sched_exec.execution_status = ScheduleExecutionStatus.RUNNING.value
        db.commit()

        self._events.emit(
            EventType.SCHEDULE_EXECUTION_STARTED,
            {
                "schedule_id": str(schedule.id),
                "schedule_name": schedule.name,
                "schedule_execution_id": str(sched_exec.id),
                "scheduled_time": target_time.isoformat(),
                "is_misfire": is_misfire,
            },
        )

        execution: AutomationExecution | None = None
        retry_notes: list[str] = []
        max_retries = max(0, min(schedule.max_retries, self._settings.scheduler_max_retry_limit))

        for attempt in range(max_retries + 1):
            try:
                if attempt == 0:
                    execution = await self._engine.create_execution(
                        db,
                        plan_id=occ_plan.id,
                        auto_start=True,
                        request_id=f"schedule:{schedule.id}",
                    )
                else:
                    assert execution is not None
                    # Strictly revalidate permissions/tools before every retry!
                    _, live_approval, live_destructive = self._validator.validate_snapshot_live(
                        db, snapshot
                    )
                    if live_approval or live_destructive:
                        retry_notes.append(
                            f"Retry {attempt} blocked: policy/destructive classification tightened."
                        )
                        break
                    execution = await self._engine.retry_execution(
                        db,
                        execution.id,
                        step_ids=None,
                        request_id=f"schedule:{schedule.id}:retry:{attempt}",
                    )
            except Exception as exc:  # noqa: BLE001
                sched_exec.execution_status = ScheduleExecutionStatus.FAILED.value
                sched_exec.error_information = str(exc)
                sched_exec.completion_time = utc_now()
                schedule.last_error = str(exc)
                schedule.last_run_at = sched_exec.actual_start_time
                db.commit()
                self._events.emit(
                    EventType.SCHEDULE_EXECUTION_FAILED,
                    {
                        "schedule_id": str(schedule.id),
                        "schedule_name": schedule.name,
                        "schedule_execution_id": str(sched_exec.id),
                        "error": str(exc),
                    },
                )
                return sched_exec

            assert execution is not None
            sched_exec.execution_id = execution.id
            schedule.last_run_at = sched_exec.actual_start_time

            if execution.status == ExecutionStatus.AWAITING_APPROVAL.value:
                self._apply_approval_expiration(db, execution)
                sched_exec.execution_status = ScheduleExecutionStatus.AWAITING_APPROVAL.value
                sched_exec.result_summary = "Paused awaiting explicit user approval."
                db.commit()
                self._events.emit(
                    EventType.SCHEDULE_APPROVAL_REQUIRED,
                    {
                        "schedule_id": str(schedule.id),
                        "schedule_name": schedule.name,
                        "schedule_execution_id": str(sched_exec.id),
                        "execution_id": str(execution.id),
                    },
                )
                return sched_exec

            if execution.status in {
                ExecutionStatus.COMPLETED.value,
                ExecutionStatus.PARTIALLY_COMPLETED.value,
            }:
                sched_exec.execution_status = (
                    ScheduleExecutionStatus.COMPLETED.value
                    if execution.status == ExecutionStatus.COMPLETED.value
                    else ScheduleExecutionStatus.PARTIALLY_COMPLETED.value
                )
                sched_exec.completion_time = execution.completed_at or utc_now()
                summary = f"Completed {execution.completed_steps}/{execution.total_steps} steps."
                if retry_notes:
                    summary = f"{summary} ({'; '.join(retry_notes)})"
                sched_exec.result_summary = summary
                sched_exec.error_information = execution.error_message
                schedule.last_error = None
                if TriggerType(schedule.trigger_type) == TriggerType.DATE:
                    schedule.status = ScheduleStatus.COMPLETED.value
                    schedule.enabled = False
                    schedule.next_run_at = None
                db.commit()
                self._events.emit(
                    EventType.SCHEDULE_EXECUTION_COMPLETED,
                    {
                        "schedule_id": str(schedule.id),
                        "schedule_name": schedule.name,
                        "schedule_execution_id": str(sched_exec.id),
                        "execution_id": str(execution.id),
                        "status": sched_exec.execution_status,
                        "retry_count": sched_exec.retry_count,
                    },
                )
                return sched_exec

            if execution.status in {
                ExecutionStatus.BLOCKED.value,
                ExecutionStatus.CANCELLED.value,
            }:
                sched_exec.execution_status = _EXECUTION_STATUS_TO_SCHEDULE_STATUS[
                    execution.status
                ].value
                sched_exec.completion_time = execution.completed_at or utc_now()
                sched_exec.error_information = execution.error_message
                sched_exec.result_summary = (
                    execution.error_message
                    or f"Execution {execution.status.lower()}."
                )
                schedule.last_error = execution.error_message
                db.commit()
                self._events.emit(
                    EventType.SCHEDULE_EXECUTION_FAILED,
                    {
                        "schedule_id": str(schedule.id),
                        "schedule_name": schedule.name,
                        "schedule_execution_id": str(sched_exec.id),
                        "execution_id": str(execution.id),
                        "error": execution.error_message,
                    },
                )
                return sched_exec

            # Failed occurrence: decide bounded safe retry vs terminal failure
            if is_destructive or has_approval:
                retry_notes.append(
                    "Auto-retry prohibited for destructive or approval-gated operations."
                )
                break

            if attempt >= max_retries:
                break

            backoff = self._policy.calculate_backoff_seconds(
                schedule.retry_backoff_seconds,
                attempt + 1,
            )
            sched_exec.retry_count = attempt + 1
            sched_exec.execution_status = ScheduleExecutionStatus.RETRYING.value
            sched_exec.error_information = execution.error_message
            note = (
                f"Attempt {attempt + 1} failed ({execution.error_message or 'error'}); "
                f"retrying in {backoff}s."
            )
            retry_notes.append(note)
            sched_exec.result_summary = "; ".join(retry_notes)
            if execution.task_id is not None:
                self._audit.record(
                    db,
                    task_id=execution.task_id,
                    level=LogLevel.WARNING,
                    event_type="schedule.retry_scheduled",
                    message=note,
                    metadata={
                        "schedule_id": str(schedule.id),
                        "schedule_execution_id": str(sched_exec.id),
                        "retry_number": attempt + 1,
                        "backoff_seconds": backoff,
                    },
                )
            db.commit()
            await self._sleep(float(backoff))

        # Finalize failure state
        sched_exec.execution_status = ScheduleExecutionStatus.FAILED.value
        sched_exec.completion_time = (execution.completed_at if execution else None) or utc_now()
        sched_exec.error_information = (execution.error_message if execution else None) or "Scheduled execution failed."
        if retry_notes:
            sched_exec.result_summary = "; ".join(retry_notes)
        schedule.last_error = sched_exec.error_information
        if TriggerType(schedule.trigger_type) == TriggerType.DATE:
            schedule.status = ScheduleStatus.FAILED.value
            schedule.enabled = False
            schedule.next_run_at = None
        db.commit()
        self._events.emit(
            EventType.SCHEDULE_EXECUTION_FAILED,
            {
                "schedule_id": str(schedule.id),
                "schedule_name": schedule.name,
                "schedule_execution_id": str(sched_exec.id),
                "execution_id": str(execution.id) if execution else None,
                "error": sched_exec.error_information,
                "retry_count": sched_exec.retry_count,
            },
        )
        return sched_exec
