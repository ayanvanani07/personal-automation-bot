"""Schedule CRUD, lifecycle state management, preview validation, and history queries."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.constants import (
    DSTResolutionPolicy,
    ExecutionStatus,
    ScheduleApprovalPolicy,
    ScheduleExecutionStatus,
    ScheduleMisfirePolicy,
    SchedulerErrorCode,
    ScheduleStatus,
    TriggerType,
)
from app.events.event_types import EventType
from app.models.automation_execution import AutomationExecution
from app.models.schedule import Schedule, ScheduleExecution
from app.scheduling.exceptions import SchedulerError
from app.scheduling.schedule_events import ScheduleEventPublisher
from app.scheduling.schedule_executor import sync_schedule_execution_from_automation
from app.scheduling.schedule_policy import SchedulePolicyEngine
from app.scheduling.schedule_validator import ScheduleValidator
from app.scheduling.schemas import (
    ScheduleCreateRequest,
    ScheduleExecutionResponse,
    ScheduleListResponse,
    ScheduleNextRunResponse,
    ScheduleResponse,
    ScheduleSummaryStats,
    ScheduleUpdateRequest,
    ScheduleValidateRequest,
    ScheduleValidateResponse,
)
from app.scheduling.trigger_manager import TriggerManager
from app.utils.datetime_utils import utc_now


class ScheduleService:
    """High-level service managing persistent schedules, transitions, and history retention."""

    def __init__(
        self,
        *,
        validator: ScheduleValidator,
        trigger_manager: TriggerManager,
        policy: SchedulePolicyEngine,
        events: ScheduleEventPublisher | None = None,
    ) -> None:
        self._validator = validator
        self._triggers = trigger_manager
        self._policy = policy
        self._events = events or ScheduleEventPublisher()

    def _get_or_404(self, db: Session, schedule_id: UUID) -> Schedule:
        row = db.get(Schedule, schedule_id)
        if row is None:
            raise SchedulerError(
                SchedulerErrorCode.SCHEDULE_NOT_FOUND,
                f"Schedule '{schedule_id}' was not found.",
                details={"schedule_id": str(schedule_id)},
            )
        return row

    def _compute_requires_approval(self, db: Session, schedule: Schedule) -> bool:
        snapshot = schedule.plan_snapshot
        if not snapshot:
            return False
        try:
            _, has_approval, _ = self._validator.validate_snapshot_live(db, snapshot)
            return has_approval
        except SchedulerError:
            return False

    def to_response(self, db: Session, schedule: Schedule) -> ScheduleResponse:
        tz = self._triggers.validate_timezone(schedule.timezone)
        return ScheduleResponse(
            id=schedule.id,
            workflow_id=schedule.workflow_id,
            plan_id=schedule.plan_id,
            name=schedule.name,
            description=schedule.description,
            trigger_type=TriggerType(schedule.trigger_type),
            trigger_configuration=dict(schedule.trigger_configuration or {}),
            timezone=schedule.timezone,
            dst_policy=DSTResolutionPolicy(schedule.dst_policy),
            status=ScheduleStatus(schedule.status),
            enabled=schedule.enabled,
            misfire_policy=ScheduleMisfirePolicy(schedule.misfire_policy),
            grace_period_seconds=schedule.grace_period_seconds,
            approval_policy=ScheduleApprovalPolicy(schedule.approval_policy),
            max_retries=schedule.max_retries,
            retry_backoff_seconds=schedule.retry_backoff_seconds,
            max_frequency_seconds=schedule.max_frequency_seconds,
            created_by=schedule.created_by,
            next_run_at=schedule.next_run_at,
            next_run_local=self._triggers.format_local(schedule.next_run_at, tz),
            last_run_at=schedule.last_run_at,
            disabled_at=schedule.disabled_at,
            last_error=schedule.last_error,
            requires_approval=self._compute_requires_approval(db, schedule),
            created_at=schedule.created_at,
            updated_at=schedule.updated_at,
        )

    def to_execution_response(self, row: ScheduleExecution) -> ScheduleExecutionResponse:
        duration: float | None = None
        if row.actual_start_time is not None and row.completion_time is not None:
            duration = round(
                max(0.0, (row.completion_time - row.actual_start_time).total_seconds()),
                3,
            )
        return ScheduleExecutionResponse(
            id=row.id,
            schedule_id=row.schedule_id,
            schedule_name=row.schedule_name,
            plan_id=row.plan_id,
            execution_id=row.execution_id,
            claim_key=row.claim_key,
            scheduled_time=row.scheduled_time,
            actual_start_time=row.actual_start_time,
            completion_time=row.completion_time,
            execution_status=ScheduleExecutionStatus(row.execution_status),
            retry_count=row.retry_count,
            error_information=row.error_information,
            result_summary=row.result_summary,
            is_misfire=row.is_misfire,
            recovery_reason=row.recovery_reason,
            created_at=row.created_at,
            duration_seconds=duration,
        )

    def validate_schedule_config(
        self,
        db: Session,
        payload: ScheduleValidateRequest,
    ) -> ScheduleValidateResponse:
        tz = self._triggers.validate_timezone(payload.timezone)
        normalized, upcoming = self._validator.validate_schedule_payload(
            trigger_type=payload.trigger_type,
            trigger_configuration=payload.trigger_configuration,
            timezone_name=payload.timezone,
            dst_policy=payload.dst_policy,
            count=payload.preview_count,
        )
        requires_approval = False
        warnings: list[str] = []
        if payload.plan_id is not None:
            _, requires_approval, is_destructive = (
                self._validator.build_and_validate_snapshot_from_plan(db, payload.plan_id)
            )
            if is_destructive:
                warnings.append(
                    "Plan contains destructive or approval-required steps; automatic retry is disabled."
                )
        if not upcoming:
            warnings.append("No future execution times match this trigger configuration.")
        return ScheduleValidateResponse(
            valid=True,
            trigger_type=payload.trigger_type,
            timezone=payload.timezone,
            dst_policy=payload.dst_policy,
            normalized_configuration=normalized,
            next_run_at=upcoming[0] if upcoming else None,
            upcoming_runs=self._triggers.build_upcoming_items(upcoming, tz),
            requires_approval=requires_approval,
            warnings=warnings,
        )

    def create_schedule(
        self,
        db: Session,
        payload: ScheduleCreateRequest,
    ) -> Schedule:
        if payload.plan_id is None and payload.workflow_id is None:
            raise SchedulerError(
                SchedulerErrorCode.PLAN_NOT_ELIGIBLE,
                "Either plan_id or workflow_id is required to create a schedule.",
            )
        self._policy.validate_retry_policy(payload.max_retries)
        existing = db.scalar(select(Schedule).where(Schedule.name == payload.name))
        if existing is not None:
            raise SchedulerError(
                SchedulerErrorCode.DUPLICATE_SCHEDULE_NAME,
                f"A schedule named '{payload.name}' already exists.",
                details={"name": payload.name},
            )

        if payload.plan_id is not None:
            snapshot, _, _ = self._validator.build_and_validate_snapshot_from_plan(
                db, payload.plan_id
            )
        else:
            assert payload.workflow_id is not None
            snapshot, _, _ = self._validator.build_and_validate_snapshot_from_workflow(
                db, payload.workflow_id
            )

        normalized, upcoming = self._validator.validate_schedule_payload(
            trigger_type=payload.trigger_type,
            trigger_configuration=payload.trigger_configuration,
            timezone_name=payload.timezone,
            dst_policy=payload.dst_policy,
            count=1,
        )
        next_run_at = upcoming[0] if upcoming else None
        if next_run_at is None:
            raise SchedulerError(
                SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                "Trigger produces no future execution time.",
            )

        schedule = Schedule(
            workflow_id=payload.workflow_id,
            plan_id=payload.plan_id,
            name=payload.name,
            description=payload.description,
            trigger_type=payload.trigger_type.value,
            trigger_configuration=normalized,
            plan_snapshot=snapshot,
            timezone=payload.timezone,
            dst_policy=payload.dst_policy.value,
            status=ScheduleStatus.ACTIVE.value,
            enabled=True,
            misfire_policy=payload.misfire_policy.value,
            grace_period_seconds=payload.grace_period_seconds,
            approval_policy=payload.approval_policy.value,
            max_retries=payload.max_retries,
            retry_backoff_seconds=payload.retry_backoff_seconds,
            max_frequency_seconds=self._triggers.min_interval_seconds,
            created_by=payload.created_by,
            next_run_at=next_run_at,
        )
        db.add(schedule)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise SchedulerError(
                SchedulerErrorCode.DUPLICATE_SCHEDULE_NAME,
                f"A schedule named '{payload.name}' already exists.",
            ) from exc
        db.refresh(schedule)
        self._events.emit(
            EventType.SCHEDULE_CREATED,
            {
                "schedule_id": str(schedule.id),
                "name": schedule.name,
                "trigger_type": schedule.trigger_type,
                "timezone": schedule.timezone,
                "next_run_at": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
            },
        )
        return schedule

    def update_schedule(
        self,
        db: Session,
        schedule_id: UUID,
        payload: ScheduleUpdateRequest,
    ) -> Schedule:
        schedule = self._get_or_404(db, schedule_id)
        if payload.max_retries is not None:
            self._policy.validate_retry_policy(payload.max_retries)

        if payload.plan_id is not None:
            snapshot, _, _ = self._validator.build_and_validate_snapshot_from_plan(
                db, payload.plan_id
            )
            schedule.plan_id = payload.plan_id
            schedule.plan_snapshot = snapshot

        new_type = payload.trigger_type or TriggerType(schedule.trigger_type)
        new_cfg = (
            payload.trigger_configuration
            if payload.trigger_configuration is not None
            else dict(schedule.trigger_configuration or {})
        )
        new_tz = payload.timezone or schedule.timezone
        new_dst = payload.dst_policy or DSTResolutionPolicy(schedule.dst_policy)

        normalized, upcoming = self._validator.validate_schedule_payload(
            trigger_type=new_type,
            trigger_configuration=new_cfg,
            timezone_name=new_tz,
            dst_policy=new_dst,
            count=1,
        )

        if payload.description is not None:
            schedule.description = payload.description
        if payload.misfire_policy is not None:
            schedule.misfire_policy = payload.misfire_policy.value
        if payload.grace_period_seconds is not None:
            schedule.grace_period_seconds = payload.grace_period_seconds
        if payload.approval_policy is not None:
            schedule.approval_policy = payload.approval_policy.value
        if payload.max_retries is not None:
            schedule.max_retries = payload.max_retries
        if payload.retry_backoff_seconds is not None:
            schedule.retry_backoff_seconds = payload.retry_backoff_seconds

        schedule.trigger_type = new_type.value
        schedule.trigger_configuration = normalized
        schedule.timezone = new_tz
        schedule.dst_policy = new_dst.value
        if schedule.status in {ScheduleStatus.ACTIVE.value, ScheduleStatus.PAUSED.value}:
            schedule.next_run_at = upcoming[0] if upcoming else None

        db.commit()
        db.refresh(schedule)
        self._events.emit(
            EventType.SCHEDULE_UPDATED,
            {
                "schedule_id": str(schedule.id),
                "name": schedule.name,
                "status": schedule.status,
                "next_run_at": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
            },
        )
        return schedule

    def _transition_status(
        self,
        db: Session,
        schedule_id: UUID,
        *,
        target: ScheduleStatus,
        event_type: EventType,
    ) -> Schedule:
        schedule = self._get_or_404(db, schedule_id)
        current = ScheduleStatus(schedule.status)
        self._policy.validate_transition(current, target)

        now = utc_now()
        if target == ScheduleStatus.ACTIVE:
            snapshot = schedule.plan_snapshot
            if snapshot is not None:
                self._validator.validate_snapshot_live(db, snapshot)
            _, upcoming = self._validator.validate_schedule_payload(
                trigger_type=TriggerType(schedule.trigger_type),
                trigger_configuration=dict(schedule.trigger_configuration or {}),
                timezone_name=schedule.timezone,
                dst_policy=DSTResolutionPolicy(schedule.dst_policy),
                now=now,
                count=1,
            )
            if not upcoming:
                raise SchedulerError(
                    SchedulerErrorCode.INVALID_TRIGGER_CONFIGURATION,
                    "Schedule cannot be activated because its trigger has no upcoming runs.",
                )
            schedule.next_run_at = upcoming[0]
            schedule.enabled = True
            schedule.disabled_at = None
        elif target == ScheduleStatus.PAUSED:
            schedule.enabled = False
        elif target == ScheduleStatus.DISABLED:
            schedule.enabled = False
            schedule.disabled_at = now
        elif target == ScheduleStatus.CANCELLED:
            schedule.enabled = False
            schedule.disabled_at = now
            schedule.next_run_at = None

        schedule.status = target.value
        db.commit()
        db.refresh(schedule)
        self._events.emit(
            event_type,
            {
                "schedule_id": str(schedule.id),
                "name": schedule.name,
                "status": schedule.status,
                "next_run_at": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
            },
        )
        return schedule

    def pause_schedule(self, db: Session, schedule_id: UUID) -> Schedule:
        return self._transition_status(
            db, schedule_id, target=ScheduleStatus.PAUSED, event_type=EventType.SCHEDULE_PAUSED
        )

    def resume_schedule(self, db: Session, schedule_id: UUID) -> Schedule:
        return self._transition_status(
            db, schedule_id, target=ScheduleStatus.ACTIVE, event_type=EventType.SCHEDULE_RESUMED
        )

    def enable_schedule(self, db: Session, schedule_id: UUID) -> Schedule:
        return self._transition_status(
            db, schedule_id, target=ScheduleStatus.ACTIVE, event_type=EventType.SCHEDULE_ENABLED
        )

    def disable_schedule(self, db: Session, schedule_id: UUID) -> Schedule:
        return self._transition_status(
            db, schedule_id, target=ScheduleStatus.DISABLED, event_type=EventType.SCHEDULE_DISABLED
        )

    def cancel_schedule(self, db: Session, schedule_id: UUID) -> Schedule:
        return self._transition_status(
            db, schedule_id, target=ScheduleStatus.CANCELLED, event_type=EventType.SCHEDULE_CANCELLED
        )

    def delete_schedule(self, db: Session, schedule_id: UUID) -> dict[str, Any]:
        """Delete a Schedule while explicitly preserving ScheduleExecution history rows."""
        schedule = self._get_or_404(db, schedule_id)
        name = schedule.name
        executions = list(
            db.scalars(
                select(ScheduleExecution).where(ScheduleExecution.schedule_id == schedule.id)
            ).all()
        )
        for exec_row in executions:
            exec_row.schedule_id = None
        db.flush()
        db.delete(schedule)
        db.commit()
        self._events.emit(
            EventType.SCHEDULE_CANCELLED,
            {
                "schedule_id": str(schedule_id),
                "name": name,
                "deleted": True,
                "preserved_executions": len(executions),
            },
        )
        return {
            "deleted": True,
            "schedule_id": str(schedule_id),
            "name": name,
            "preserved_executions": len(executions),
        }

    def get_schedule(self, db: Session, schedule_id: UUID) -> Schedule:
        return self._get_or_404(db, schedule_id)

    def list_schedules(
        self,
        db: Session,
        *,
        status: ScheduleStatus | None = None,
        trigger_type: TriggerType | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> ScheduleListResponse:
        base_stmt = select(Schedule)
        count_stmt = select(func.count()).select_from(Schedule)
        if status is not None:
            base_stmt = base_stmt.where(Schedule.status == status.value)
            count_stmt = count_stmt.where(Schedule.status == status.value)
        if trigger_type is not None:
            base_stmt = base_stmt.where(Schedule.trigger_type == trigger_type.value)
            count_stmt = count_stmt.where(Schedule.trigger_type == trigger_type.value)

        total = int(db.scalar(count_stmt) or 0)
        rows = list(
            db.scalars(
                base_stmt.order_by(Schedule.created_at.desc(), Schedule.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        all_statuses = list(db.scalars(select(Schedule.status)).all())
        summary = ScheduleSummaryStats(
            total_schedules=len(all_statuses),
            active_schedules=sum(1 for s in all_statuses if s == ScheduleStatus.ACTIVE.value),
            paused_schedules=sum(1 for s in all_statuses if s == ScheduleStatus.PAUSED.value),
            disabled_schedules=sum(1 for s in all_statuses if s == ScheduleStatus.DISABLED.value),
            failed_schedules=sum(1 for s in all_statuses if s == ScheduleStatus.FAILED.value),
            completed_schedules=sum(1 for s in all_statuses if s == ScheduleStatus.COMPLETED.value),
            cancelled_schedules=sum(1 for s in all_statuses if s == ScheduleStatus.CANCELLED.value),
        )
        return ScheduleListResponse(
            items=[self.to_response(db, row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
            summary=summary,
        )

    def get_next_run(
        self,
        db: Session,
        schedule_id: UUID,
        *,
        count: int = 5,
    ) -> ScheduleNextRunResponse:
        schedule = self._get_or_404(db, schedule_id)
        tz = self._triggers.validate_timezone(schedule.timezone)
        if schedule.status not in {ScheduleStatus.ACTIVE.value, ScheduleStatus.PAUSED.value}:
            return ScheduleNextRunResponse(
                schedule_id=schedule.id,
                status=ScheduleStatus(schedule.status),
                timezone=schedule.timezone,
                next_run_at=None,
                next_run_local=None,
                upcoming_runs=[],
            )
        _, upcoming = self._validator.validate_schedule_payload(
            trigger_type=TriggerType(schedule.trigger_type),
            trigger_configuration=dict(schedule.trigger_configuration or {}),
            timezone_name=schedule.timezone,
            dst_policy=DSTResolutionPolicy(schedule.dst_policy),
            now=utc_now(),
            count=count,
        )
        next_utc = schedule.next_run_at or (upcoming[0] if upcoming else None)
        return ScheduleNextRunResponse(
            schedule_id=schedule.id,
            status=ScheduleStatus(schedule.status),
            timezone=schedule.timezone,
            next_run_at=next_utc,
            next_run_local=self._triggers.format_local(next_utc, tz),
            upcoming_runs=self._triggers.build_upcoming_items(upcoming, tz),
        )

    def list_executions(
        self,
        db: Session,
        *,
        schedule_id: UUID | None = None,
        status: ScheduleExecutionStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ScheduleExecutionResponse], int]:
        if schedule_id is not None:
            self._get_or_404(db, schedule_id)

        # Keep awaiting-approval records aligned if user resolved execution directly
        waiting = list(
            db.scalars(
                select(ScheduleExecution).where(
                    ScheduleExecution.execution_status
                    == ScheduleExecutionStatus.AWAITING_APPROVAL.value,
                    ScheduleExecution.execution_id.is_not(None),
                )
            ).all()
        )
        for row in waiting:
            if row.execution_id is not None:
                auto_exec = db.get(AutomationExecution, row.execution_id)
                if auto_exec is not None and auto_exec.status != ExecutionStatus.AWAITING_APPROVAL.value:
                    sync_schedule_execution_from_automation(db, auto_exec.id, events=self._events)

        stmt = select(ScheduleExecution)
        count_stmt = select(func.count()).select_from(ScheduleExecution)
        if schedule_id is not None:
            stmt = stmt.where(ScheduleExecution.schedule_id == schedule_id)
            count_stmt = count_stmt.where(ScheduleExecution.schedule_id == schedule_id)
        if status is not None:
            stmt = stmt.where(ScheduleExecution.execution_status == status.value)
            count_stmt = count_stmt.where(ScheduleExecution.execution_status == status.value)

        total = int(db.scalar(count_stmt) or 0)
        rows = list(
            db.scalars(
                stmt.order_by(
                    ScheduleExecution.scheduled_time.desc(),
                    ScheduleExecution.created_at.desc(),
                )
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return [self.to_execution_response(r) for r in rows], total
