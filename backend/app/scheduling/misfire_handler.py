"""Deterministic misfire detection and catch-up/skip policy enforcement."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.constants import (
    DSTResolutionPolicy,
    ScheduleExecutionStatus,
    ScheduleMisfirePolicy,
    ScheduleStatus,
    TriggerType,
)
from app.events.event_types import EventType
from app.models.schedule import Schedule, ScheduleExecution
from app.scheduling.schedule_events import ScheduleEventPublisher
from app.scheduling.trigger_manager import TriggerManager
from app.utils.datetime_utils import utc_now


@dataclass(frozen=True, slots=True)
class MisfireResolution:
    """Outcome of inspecting a past-due active schedule."""

    should_execute_once: bool
    catchup_scheduled_time: datetime | None
    next_future_run: datetime | None
    skipped_recorded: bool


class MisfireHandler:
    """Apply SKIP, RUN_ONCE_AFTER_RESTART, or RUN_IF_WITHIN_GRACE_PERIOD safely."""

    def __init__(
        self,
        *,
        trigger_manager: TriggerManager,
        events: ScheduleEventPublisher | None = None,
    ) -> None:
        self._triggers = trigger_manager
        self._events = events or ScheduleEventPublisher()

    def _compute_future_next_run(
        self,
        schedule: Schedule,
        *,
        after: datetime,
    ) -> datetime | None:
        t_type = TriggerType(schedule.trigger_type)
        if t_type == TriggerType.DATE:
            return None
        trigger, _, tz = self._triggers.normalize_and_build_trigger(
            trigger_type=t_type,
            trigger_configuration=dict(schedule.trigger_configuration or {}),
            timezone_name=schedule.timezone,
            dst_policy=DSTResolutionPolicy(schedule.dst_policy),
            now=after,
        )
        upcoming = self._triggers.compute_upcoming_runs(
            trigger,
            tz=tz,
            dst_policy=DSTResolutionPolicy(schedule.dst_policy),
            after=after,
            count=1,
        )
        return upcoming[0] if upcoming else None

    def _record_skipped_misfire(
        self,
        db: Session,
        schedule: Schedule,
        *,
        scheduled_time: datetime,
        reason: str,
    ) -> bool:
        claim_key = f"{schedule.id}:{int(scheduled_time.timestamp())}:misfire"
        existing = (
            db.query(ScheduleExecution)
            .filter(ScheduleExecution.claim_key == claim_key)
            .first()
        )
        if existing is not None:
            return False

        row = ScheduleExecution(
            schedule_id=schedule.id,
            schedule_name=schedule.name,
            claim_key=claim_key,
            scheduled_time=scheduled_time,
            actual_start_time=utc_now(),
            completion_time=utc_now(),
            execution_status=ScheduleExecutionStatus.SKIPPED.value,
            retry_count=0,
            is_misfire=True,
            recovery_reason=reason[:160],
            result_summary=reason,
        )
        db.add(row)
        self._events.emit(
            EventType.SCHEDULE_EXECUTION_SKIPPED,
            {
                "schedule_id": str(schedule.id),
                "schedule_name": schedule.name,
                "scheduled_time": scheduled_time.isoformat(),
                "reason": reason,
                "is_misfire": True,
            },
        )
        return True

    def handle_due_schedule(
        self,
        db: Session,
        schedule: Schedule,
        *,
        now: datetime | None = None,
    ) -> MisfireResolution:
        """Inspect a schedule whose next_run_at <= current_now and prevent bursts."""
        current_now = (now or utc_now()).astimezone(UTC)
        scheduled_at = schedule.next_run_at
        if scheduled_at is None or scheduled_at > current_now:
            return MisfireResolution(
                should_execute_once=False,
                catchup_scheduled_time=None,
                next_future_run=scheduled_at,
                skipped_recorded=False,
            )

        elapsed_seconds = (current_now - scheduled_at).total_seconds()
        policy = ScheduleMisfirePolicy(schedule.misfire_policy)
        next_future = self._compute_future_next_run(schedule, after=current_now + timedelta(seconds=1))

        self._events.emit(
            EventType.SCHEDULE_MISFIRE_DETECTED,
            {
                "schedule_id": str(schedule.id),
                "schedule_name": schedule.name,
                "scheduled_time": scheduled_at.isoformat(),
                "misfire_policy": policy.value,
                "delay_seconds": round(elapsed_seconds, 2),
            },
        )

        # Tiny jitter (< 2s) is treated as on-time normal tick rather than misfire skip
        if elapsed_seconds <= 2.0:
            return MisfireResolution(
                should_execute_once=True,
                catchup_scheduled_time=scheduled_at,
                next_future_run=next_future,
                skipped_recorded=False,
            )

        if policy == ScheduleMisfirePolicy.RUN_ONCE_AFTER_RESTART:
            schedule.next_run_at = next_future
            db.commit()
            return MisfireResolution(
                should_execute_once=True,
                catchup_scheduled_time=scheduled_at,
                next_future_run=next_future,
                skipped_recorded=False,
            )

        if policy == ScheduleMisfirePolicy.RUN_IF_WITHIN_GRACE_PERIOD:
            if elapsed_seconds <= float(schedule.grace_period_seconds):
                schedule.next_run_at = next_future
                db.commit()
                return MisfireResolution(
                    should_execute_once=True,
                    catchup_scheduled_time=scheduled_at,
                    next_future_run=next_future,
                    skipped_recorded=False,
                )
            skipped = self._record_skipped_misfire(
                db,
                schedule,
                scheduled_time=scheduled_at,
                reason=f"Skipped missed run ({int(elapsed_seconds)}s > {schedule.grace_period_seconds}s grace period).",
            )
            schedule.next_run_at = next_future
            if TriggerType(schedule.trigger_type) == TriggerType.DATE:
                schedule.status = ScheduleStatus.COMPLETED.value
                schedule.enabled = False
            db.commit()
            return MisfireResolution(
                should_execute_once=False,
                catchup_scheduled_time=None,
                next_future_run=next_future,
                skipped_recorded=skipped,
            )

        # Default: SKIP
        skipped = self._record_skipped_misfire(
            db,
            schedule,
            scheduled_time=scheduled_at,
            reason="Missed occurrence skipped per SKIP misfire policy.",
        )
        schedule.next_run_at = next_future
        if TriggerType(schedule.trigger_type) == TriggerType.DATE:
            schedule.status = ScheduleStatus.COMPLETED.value
            schedule.enabled = False
        db.commit()
        return MisfireResolution(
            should_execute_once=False,
            catchup_scheduled_time=None,
            next_future_run=next_future,
            skipped_recorded=skipped,
        )
