"""Startup recovery manager reconciling interrupted executions and past-due misfires."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import ScheduleExecutionStatus, ScheduleStatus
from app.models.schedule import Schedule, ScheduleExecution
from app.scheduling.misfire_handler import MisfireHandler
from app.utils.datetime_utils import utc_now


@dataclass(frozen=True, slots=True)
class RecoveryTarget:
    """Single non-burst catch-up execution scheduled for recovery."""

    schedule_id: UUID
    scheduled_time: datetime
    recovery_reason: str


@dataclass(slots=True)
class RecoveryReport:
    """Auditable summary of scheduler startup recovery work."""

    interrupted_executions_closed: int = 0
    due_schedules_checked: int = 0
    misfires_skipped: int = 0
    catchup_targets: list[RecoveryTarget] = field(default_factory=list)


class RecoveryManager:
    """Recover persisted scheduling state cleanly on restart without execution bursts."""

    def __init__(self, *, misfire_handler: MisfireHandler) -> None:
        self._misfire = misfire_handler

    def recover_on_startup(
        self,
        db: Session,
        *,
        now: datetime | None = None,
    ) -> RecoveryReport:
        """Close interrupted executions and resolve missed ACTIVE schedules once per schedule."""
        current_now = (now or utc_now()).astimezone(UTC)
        report = RecoveryReport()

        interrupted = list(
            db.scalars(
                select(ScheduleExecution).where(
                    ScheduleExecution.execution_status.in_(
                        [
                            ScheduleExecutionStatus.CLAIMED.value,
                            ScheduleExecutionStatus.RUNNING.value,
                            ScheduleExecutionStatus.RETRYING.value,
                        ]
                    )
                )
            ).all()
        )
        for row in interrupted:
            row.execution_status = ScheduleExecutionStatus.FAILED.value
            row.completion_time = current_now
            row.recovery_reason = "Interrupted by application shutdown before completion."
            if not row.error_information:
                row.error_information = row.recovery_reason
            report.interrupted_executions_closed += 1

        if interrupted:
            db.commit()

        due_schedules = list(
            db.scalars(
                select(Schedule)
                .where(
                    Schedule.status == ScheduleStatus.ACTIVE.value,
                    Schedule.enabled.is_(True),
                    Schedule.next_run_at.is_not(None),
                    Schedule.next_run_at <= current_now,
                )
                .order_by(Schedule.next_run_at.asc())
            ).all()
        )

        for schedule in due_schedules:
            report.due_schedules_checked += 1
            resolution = self._misfire.handle_due_schedule(db, schedule, now=current_now)
            if resolution.skipped_recorded:
                report.misfires_skipped += 1
            elif resolution.should_execute_once and resolution.catchup_scheduled_time is not None:
                report.catchup_targets.append(
                    RecoveryTarget(
                        schedule_id=schedule.id,
                        scheduled_time=resolution.catchup_scheduled_time,
                        recovery_reason="Catch-up recovery executed once after restart.",
                    )
                )

        return report
