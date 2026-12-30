"""APScheduler lifecycle manager with duplicate-instance guard and recovery coordination."""

import asyncio
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.automation.engine import AutomationEngine
from app.core.config import Settings
from app.core.constants import (
    DSTResolutionPolicy,
    SchedulerErrorCode,
    ScheduleStatus,
    TriggerType,
)
from app.database.session import session_scope
from app.events.event_manager import EventManager
from app.models.schedule import Schedule, ScheduleExecution
from app.scheduling.exceptions import SchedulerError
from app.scheduling.misfire_handler import MisfireHandler
from app.scheduling.recovery_manager import RecoveryManager, RecoveryReport
from app.scheduling.schedule_events import ScheduleEventPublisher
from app.scheduling.schedule_executor import ScheduleExecutor
from app.scheduling.schedule_policy import SchedulePolicyEngine
from app.scheduling.schedule_service import ScheduleService
from app.scheduling.schedule_validator import ScheduleValidator
from app.scheduling.trigger_manager import TriggerManager
from app.security.permission_manager import PermissionManager
from app.tools.registry import ToolRegistry
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

_MANAGER_GUARD_LOCK = threading.Lock()
_ACTIVE_MANAGER: "SchedulerManager | None" = None


class SchedulerManager:
    """Own APScheduler lifecycle, job registration, startup recovery, and deterministic triggers."""

    def __init__(
        self,
        *,
        automation_engine: AutomationEngine,
        settings: Settings,
        tool_registry: ToolRegistry,
        permission_manager: PermissionManager,
        allowed_roots: tuple[Path, ...] | None = None,
        event_manager: EventManager | None = None,
        db_session_factory: Callable[[], Session] | None = None,
    ) -> None:
        self._engine = automation_engine
        self._settings = settings
        self._events = ScheduleEventPublisher(event_manager)
        self._triggers = TriggerManager(
            min_interval_seconds=settings.scheduler_min_interval_seconds
        )
        self._policy = SchedulePolicyEngine(max_retry_limit=settings.scheduler_max_retry_limit)
        self._validator = ScheduleValidator(
            tool_registry=tool_registry,
            permission_manager=permission_manager,
            allowed_roots=(
                allowed_roots
                if allowed_roots is not None
                else settings.resolved_allowed_filesystem_roots
            ),
            trigger_manager=self._triggers,
        )
        self._misfire = MisfireHandler(trigger_manager=self._triggers, events=self._events)
        self._recovery = RecoveryManager(misfire_handler=self._misfire)
        self._executor = ScheduleExecutor(
            automation_engine=automation_engine,
            validator=self._validator,
            trigger_manager=self._triggers,
            policy=self._policy,
            settings=settings,
            events=self._events,
        )
        self._service = ScheduleService(
            validator=self._validator,
            trigger_manager=self._triggers,
            policy=self._policy,
            events=self._events,
        )
        self._session_factory = db_session_factory
        self._scheduler: AsyncIOScheduler | None = None
        self._running = False
        self._last_recovery_report = RecoveryReport()
        self._background_tasks: set[asyncio.Task[None]] = set()

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def service(self) -> ScheduleService:
        return self._service

    @property
    def executor(self) -> ScheduleExecutor:
        return self._executor

    @property
    def trigger_manager(self) -> TriggerManager:
        return self._triggers

    @property
    def validator(self) -> ScheduleValidator:
        return self._validator

    @property
    def last_recovery_report(self) -> RecoveryReport:
        return self._last_recovery_report

    def _open_session(self) -> tuple[Session, bool]:
        if self._session_factory is not None:
            return self._session_factory(), True
        return session_scope().__enter__(), False

    def start(self, loop: asyncio.AbstractEventLoop | None = None) -> RecoveryReport:
        """Start the single active AsyncIOScheduler instance and perform startup recovery."""
        global _ACTIVE_MANAGER
        with _MANAGER_GUARD_LOCK:
            if _ACTIVE_MANAGER is not None and _ACTIVE_MANAGER is not self and _ACTIVE_MANAGER.is_running:
                raise SchedulerError(
                    SchedulerErrorCode.SCHEDULER_ALREADY_RUNNING,
                    "Another active SchedulerManager instance is already running in this process.",
                )
            if self._running:
                raise SchedulerError(
                    SchedulerErrorCode.SCHEDULER_ALREADY_RUNNING,
                    "SchedulerManager is already running.",
                )
            _ACTIVE_MANAGER = self
            self._running = True

        try:
            active_loop = loop or asyncio.get_running_loop()
            self._scheduler = AsyncIOScheduler(event_loop=active_loop, timezone=UTC)

            if self._settings.scheduler_enabled:
                self._scheduler.start()
                with session_scope() as db:
                    report = self._recovery.recover_on_startup(db)
                    self._last_recovery_report = report
                    self.sync_active_jobs(db)
                    if report.catchup_targets:
                        task = active_loop.create_task(self._run_catchup_targets(report.catchup_targets))
                        self._background_tasks.add(task)
                        task.add_done_callback(self._background_tasks.discard)
                logger.info(
                    "SchedulerManager started (recovered=%d interrupted, misfires_skipped=%d, catchups=%d)",
                    report.interrupted_executions_closed,
                    report.misfires_skipped,
                    len(report.catchup_targets),
                )
                return report
            return RecoveryReport()
        except Exception:
            self.shutdown()
            raise

    async def _run_catchup_targets(self, targets: list) -> None:
        for target in targets:
            if not self._running:
                break
            try:
                with session_scope() as db:
                    await self._executor.execute_schedule_occurrence(
                        db,
                        target.schedule_id,
                        scheduled_time=target.scheduled_time,
                        is_misfire=True,
                        recovery_reason=target.recovery_reason,
                        advance_next_run=False,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Startup catch-up execution failed for %s: %s", target.schedule_id, exc)

    def shutdown(self) -> None:
        """Stop APScheduler cleanly and release the process-wide scheduler slot."""
        global _ACTIVE_MANAGER
        for task in list(self._background_tasks):
            if not task.done():
                task.cancel()
        self._background_tasks.clear()

        if self._scheduler is not None:
            try:
                if self._scheduler.running:
                    self._scheduler.shutdown(wait=False)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Error during APScheduler shutdown: %s", exc)
            finally:
                self._scheduler = None

        self._running = False
        with _MANAGER_GUARD_LOCK:
            if _ACTIVE_MANAGER is self:
                _ACTIVE_MANAGER = None

    async def _on_job_fired(self, schedule_id_str: str, scheduled_time_iso: str | None = None) -> None:
        schedule_id = UUID(schedule_id_str)
        target_time: datetime | None = None
        if scheduled_time_iso:
            try:
                target_time = datetime.fromisoformat(scheduled_time_iso).astimezone(UTC)
            except ValueError:
                target_time = None
        with session_scope() as db:
            schedule = db.get(Schedule, schedule_id)
            if schedule is None or schedule.status != ScheduleStatus.ACTIVE.value or not schedule.enabled:
                self.remove_job(schedule_id)
                return
            fire_at = target_time or schedule.next_run_at or utc_now()
            await self._executor.execute_schedule_occurrence(
                db,
                schedule_id,
                scheduled_time=fire_at,
                advance_next_run=True,
            )

    def sync_active_jobs(self, db: Session) -> None:
        """Synchronize APScheduler in-memory jobs from persisted ACTIVE schedules."""
        if self._scheduler is None or not self._scheduler.running:
            return
        active_rows = list(
            db.scalars(
                select(Schedule).where(
                    Schedule.status == ScheduleStatus.ACTIVE.value,
                    Schedule.enabled.is_(True),
                    Schedule.next_run_at.is_not(None),
                )
            ).all()
        )
        for row in active_rows:
            self.register_or_update_job(row)

    def register_or_update_job(self, schedule: Schedule) -> None:
        """Register or reschedule an ACTIVE schedule in APScheduler."""
        if self._scheduler is None or not self._scheduler.running:
            return
        if schedule.status != ScheduleStatus.ACTIVE.value or not schedule.enabled:
            self.remove_job(schedule.id)
            return

        trigger, _, _ = self._triggers.normalize_and_build_trigger(
            trigger_type=TriggerType(schedule.trigger_type),
            trigger_configuration=dict(schedule.trigger_configuration or {}),
            timezone_name=schedule.timezone,
            dst_policy=DSTResolutionPolicy(schedule.dst_policy),
        )
        grace_seconds = max(2, schedule.grace_period_seconds)
        self._scheduler.add_job(
            self._on_job_fired,
            trigger=trigger,
            id=str(schedule.id),
            args=[str(schedule.id)],
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=grace_seconds,
            next_run_time=schedule.next_run_at,
        )

    def remove_job(self, schedule_id: UUID) -> None:
        if self._scheduler is None:
            return
        try:
            self._scheduler.remove_job(str(schedule_id))
        except JobLookupError:
            pass

    def pause_job(self, schedule_id: UUID) -> None:
        self.remove_job(schedule_id)

    def resume_job(self, schedule: Schedule) -> None:
        self.register_or_update_job(schedule)

    async def run_schedule_now(
        self,
        db: Session,
        schedule_id: UUID,
    ) -> ScheduleExecution | None:
        """Execute a schedule immediately through AutomationEngine with full revalidation."""
        now = utc_now()
        return await self._executor.execute_schedule_occurrence(
            db,
            schedule_id,
            scheduled_time=now,
            is_misfire=False,
            recovery_reason="Manual immediate trigger",
            advance_next_run=False,
            allow_when_paused_manual=False,
            custom_claim_suffix=f"manual:{int(now.timestamp() * 1000)}",
        )

    async def trigger_due_schedules(
        self,
        db: Session,
        *,
        now: datetime | None = None,
    ) -> list[ScheduleExecution]:
        """Deterministically evaluate all ACTIVE due schedules via MisfireHandler + ScheduleExecutor."""
        current_now = (now or utc_now()).astimezone(UTC)
        due_rows = list(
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
        results: list[ScheduleExecution] = []
        for row in due_rows:
            resolution = self._misfire.handle_due_schedule(db, row, now=current_now)
            if resolution.should_execute_once and resolution.catchup_scheduled_time is not None:
                delay = (current_now - resolution.catchup_scheduled_time).total_seconds()
                exec_row = await self._executor.execute_schedule_occurrence(
                    db,
                    row.id,
                    scheduled_time=resolution.catchup_scheduled_time,
                    is_misfire=delay > 2.0,
                    recovery_reason="Triggered missed occurrence" if delay > 2.0 else None,
                    advance_next_run=delay <= 2.0,
                )
                if exec_row is not None:
                    results.append(exec_row)
            self.register_or_update_job(row)
        return results
