"""Unit tests for Phase 9 trigger validation, DST rules, misfire policies, claims, and retries."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import ClassVar
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session

from app.automation.engine import AutomationEngine
from app.core.config import Settings
from app.core.constants import (
    AIPlanStatus,
    ApprovalStatus,
    DSTResolutionPolicy,
    ExecutionStatus,
    OrchestrationIntent,
    PlanComplexity,
    PolicyDecision,
    RiskLevel,
    ScheduleApprovalPolicy,
    ScheduleExecutionStatus,
    ScheduleMisfirePolicy,
    SchedulerErrorCode,
    ScheduleStatus,
    TriggerType,
)
from app.core.exceptions import PermissionDeniedError
from app.database.initialization import initialize_database
from app.database.session import dispose_engine, get_session_factory
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.schedule import Schedule
from app.scheduling.exceptions import SchedulerError
from app.scheduling.misfire_handler import MisfireHandler
from app.scheduling.schedule_executor import ScheduleExecutor
from app.scheduling.schedule_policy import SchedulePolicyEngine
from app.scheduling.schedule_validator import ScheduleValidator
from app.scheduling.scheduler_manager import SchedulerManager
from app.scheduling.trigger_manager import TriggerManager
from app.schemas.conversation import ConversationCreate
from app.schemas.task import TaskCreate
from app.security.approval_manager import ApprovalManager
from app.security.permission_manager import PermissionManager
from app.security.policy_engine import PolicyEngine
from app.services import conversation_service, task_service
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.registry import ToolRegistry, build_default_tool_registry


def _init_db(isolated_settings: Settings) -> Session:
    initialize_database(isolated_settings)
    return get_session_factory()()


def _make_plan(
    db: Session,
    *,
    tool_name: str = "system_info",
    parameters: dict | None = None,
    risk_level: RiskLevel = RiskLevel.LOW,
    policy_decision: PolicyDecision = PolicyDecision.ALLOW,
    requires_approval: bool = False,
) -> AIPlan:
    conv = conversation_service.create_conversation(db, ConversationCreate(title="Unit Schedule"))
    plan = AIPlan(
        conversation_id=conv.id,
        intent=OrchestrationIntent.SYSTEM_INFORMATION.value,
        confidence=1.0,
        user_request="Scheduled check",
        summary="Scheduled system check",
        user_explanation="Run check.",
        status=(
            AIPlanStatus.AWAITING_APPROVAL.value
            if requires_approval
            else AIPlanStatus.VALIDATED.value
        ),
        estimated_complexity=PlanComplexity.LOW.value,
        is_validated=True,
    )
    plan.steps.append(
        AIPlanStep(
            step_id="step_1",
            sequence=1,
            tool_name=tool_name,
            description=f"Run {tool_name}",
            parameters=parameters or {},
            depends_on=[],
            risk_level=risk_level.value,
            policy_decision=policy_decision.value,
            requires_approval=requires_approval,
            validation_status="valid",
        )
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


class _FlakyReadOnlyTool(ToolInterface):
    """Test helper failing cleanly twice before succeeding."""

    definition: ClassVar[ToolDefinition] = ToolDefinition(
        name="flaky_readonly",
        description="Non-destructive read-only test tool.",
        category="system",
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    )

    def __init__(self, failures_before_success: int) -> None:
        self.failures_remaining = failures_before_success
        self.calls = 0

    def validate_parameters(self, parameters: dict) -> dict:
        return dict(parameters)

    def execute(self, parameters: dict, context) -> ToolResult:  # type: ignore[override]
        self.calls += 1
        if self.failures_remaining > 0:
            self.failures_remaining -= 1
            return ToolResult(
                success=False,
                tool_name=self.definition.name,
                message="Transient network timeout",
                error="Transient network timeout",
            )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message="Recovered",
            data={"attempt": self.calls, "status": "recovered"},
        )


@pytest.mark.unit
def test_trigger_validation_frequency_bounds_and_timezone_errors() -> None:
    tm = TriggerManager(min_interval_seconds=60)

    # Valid 5-field cron & IANA timezone
    trigger, normalized, tz = tm.normalize_and_build_trigger(
        trigger_type=TriggerType.CRON,
        trigger_configuration={"cron_expression": "0 9 * * 1-5"},
        timezone_name="America/New_York",
        dst_policy=DSTResolutionPolicy.EARLIER,
        now=datetime(2026, 1, 5, 10, 0, tzinfo=UTC),
    )
    assert tz == ZoneInfo("America/New_York")
    assert normalized["cron_expression"] == "0 9 * * 1-5"
    runs = tm.compute_upcoming_runs(
        trigger,
        tz=tz,
        dst_policy=DSTResolutionPolicy.EARLIER,
        after=datetime(2026, 1, 5, 10, 0, tzinfo=UTC),
        count=3,
    )
    assert len(runs) == 3

    # Interval below minimum frequency fails cleanly
    with pytest.raises(SchedulerError) as exc_freq:
        tm.normalize_and_build_trigger(
            trigger_type=TriggerType.INTERVAL,
            trigger_configuration={"seconds": 15},
            timezone_name="UTC",
            dst_policy=DSTResolutionPolicy.EARLIER,
        )
    assert exc_freq.value.scheduler_error_code == SchedulerErrorCode.FREQUENCY_LIMIT_EXCEEDED

    # Invalid cron field count fails cleanly
    with pytest.raises(SchedulerError) as exc_cron:
        tm.normalize_and_build_trigger(
            trigger_type=TriggerType.CRON,
            trigger_configuration={"cron_expression": "0 9 * *"},
            timezone_name="UTC",
            dst_policy=DSTResolutionPolicy.EARLIER,
        )
    assert exc_cron.value.scheduler_error_code == SchedulerErrorCode.INVALID_CRON_EXPRESSION

    # Invalid timezone fails cleanly
    with pytest.raises(SchedulerError) as exc_tz:
        tm.validate_timezone("Mars/Olympus_Mons")
    assert exc_tz.value.scheduler_error_code == SchedulerErrorCode.INVALID_TIMEZONE


@pytest.mark.unit
def test_dst_nonexistent_and_ambiguous_resolution_policies() -> None:
    tm = TriggerManager(min_interval_seconds=60)
    ny_tz = tm.validate_timezone("America/New_York")

    # 1. Spring-forward gap: 2025-03-09 02:30 does not exist in America/New_York
    skipped = tm.resolve_local_datetime(
        "2025-03-09T02:30:00",
        ny_tz,
        DSTResolutionPolicy.SKIP,
    )
    assert skipped is None

    earlier = tm.resolve_local_datetime(
        "2025-03-09T02:30:00",
        ny_tz,
        DSTResolutionPolicy.EARLIER,
    )
    later = tm.resolve_local_datetime(
        "2025-03-09T02:30:00",
        ny_tz,
        DSTResolutionPolicy.LATER,
    )
    assert earlier is not None and later is not None and earlier.tzinfo == UTC

    with pytest.raises(SchedulerError) as exc_gap:
        tm.resolve_local_datetime("2025-03-09T02:30:00", ny_tz, DSTResolutionPolicy.RAISE)
    assert exc_gap.value.scheduler_error_code == SchedulerErrorCode.NONEXISTENT_LOCAL_TIME

    # 2. Fall-back ambiguous fold: 2025-11-02 01:30 occurs twice (EDT 05:30Z and EST 06:30Z)
    fold_earlier = tm.resolve_local_datetime(
        "2025-11-02T01:30:00",
        ny_tz,
        DSTResolutionPolicy.EARLIER,
    )
    fold_later = tm.resolve_local_datetime(
        "2025-11-02T01:30:00",
        ny_tz,
        DSTResolutionPolicy.LATER,
    )
    assert fold_earlier == datetime(2025, 11, 2, 5, 30, tzinfo=UTC)
    assert fold_later == datetime(2025, 11, 2, 6, 30, tzinfo=UTC)
    assert tm.resolve_local_datetime("2025-11-02T01:30:00", ny_tz, DSTResolutionPolicy.SKIP) is None

    with pytest.raises(SchedulerError) as exc_ambig:
        tm.resolve_local_datetime("2025-11-02T01:30:00", ny_tz, DSTResolutionPolicy.RAISE)
    assert exc_ambig.value.scheduler_error_code == SchedulerErrorCode.AMBIGUOUS_LOCAL_TIME


@pytest.mark.unit
def test_schedule_lifecycle_transitions_and_approval_expiration(
    isolated_settings: Settings,
) -> None:
    policy = SchedulePolicyEngine(max_retry_limit=5)
    policy.validate_transition(ScheduleStatus.ACTIVE, ScheduleStatus.PAUSED)
    policy.validate_transition(ScheduleStatus.PAUSED, ScheduleStatus.ACTIVE)
    policy.validate_transition(ScheduleStatus.DISABLED, ScheduleStatus.CANCELLED)

    with pytest.raises(SchedulerError) as exc_trans:
        policy.validate_transition(ScheduleStatus.CANCELLED, ScheduleStatus.ACTIVE)
    assert exc_trans.value.scheduler_error_code == SchedulerErrorCode.INVALID_SCHEDULE_TRANSITION

    with pytest.raises(SchedulerError):
        policy.validate_transition(ScheduleStatus.COMPLETED, ScheduleStatus.PAUSED)

    db = _init_db(isolated_settings)
    try:
        conv = conversation_service.create_conversation(db, ConversationCreate(title="Expire Check"))
        task = task_service.create_task(db, TaskCreate(title="Scheduled Action", conversation_id=conv.id))
        mgr = ApprovalManager()
        approval = mgr.create_request(
            db,
            task_id=task.id,
            action_type="tool:file_manager",
            target="artifacts/x.txt",
            parameters_snapshot={"action": "delete", "source": "artifacts/x.txt"},
            expires_at=datetime(2024, 1, 1, 0, 0, tzinfo=UTC),
        )
        with pytest.raises(PermissionDeniedError):
            mgr.approve(db, approval.id)

        db.refresh(approval)
        assert approval.status == ApprovalStatus.EXPIRED.value
    finally:
        db.close()
        dispose_engine()


@pytest.mark.unit
def test_misfire_policies_and_anti_burst_recovery(isolated_settings: Settings) -> None:
    db = _init_db(isolated_settings)
    try:
        tm = TriggerManager(min_interval_seconds=60)
        handler = MisfireHandler(trigger_manager=tm)
        now = datetime(2026, 2, 1, 12, 0, tzinfo=UTC)
        past = now - timedelta(minutes=20)

        # SKIP policy records a skipped occurrence and advances cleanly
        s_skip = Schedule(
            name="misfire-skip",
            trigger_type=TriggerType.INTERVAL.value,
            trigger_configuration={"minutes": 5},
            timezone="UTC",
            dst_policy=DSTResolutionPolicy.EARLIER.value,
            status=ScheduleStatus.ACTIVE.value,
            enabled=True,
            misfire_policy=ScheduleMisfirePolicy.SKIP.value,
            grace_period_seconds=60,
            approval_policy=ScheduleApprovalPolicy.WAIT_FOR_APPROVAL.value,
            next_run_at=past,
        )
        db.add(s_skip)
        db.commit()
        res_skip = handler.handle_due_schedule(db, s_skip, now=now)
        assert res_skip.should_execute_once is False
        assert res_skip.skipped_recorded is True
        assert s_skip.next_run_at is not None and s_skip.next_run_at > now

        # RUN_ONCE_AFTER_RESTART runs at most ONCE without bursting missed ticks
        s_once = Schedule(
            name="misfire-once",
            trigger_type=TriggerType.INTERVAL.value,
            trigger_configuration={"minutes": 5},
            timezone="UTC",
            dst_policy=DSTResolutionPolicy.EARLIER.value,
            status=ScheduleStatus.ACTIVE.value,
            enabled=True,
            misfire_policy=ScheduleMisfirePolicy.RUN_ONCE_AFTER_RESTART.value,
            grace_period_seconds=60,
            approval_policy=ScheduleApprovalPolicy.WAIT_FOR_APPROVAL.value,
            next_run_at=past,
        )
        db.add(s_once)
        db.commit()
        res_once = handler.handle_due_schedule(db, s_once, now=now)
        assert res_once.should_execute_once is True
        assert res_once.catchup_scheduled_time == past
        assert s_once.next_run_at is not None and s_once.next_run_at > now

        # RUN_IF_WITHIN_GRACE_PERIOD respects grace threshold
        s_grace = Schedule(
            name="misfire-grace",
            trigger_type=TriggerType.INTERVAL.value,
            trigger_configuration={"minutes": 5},
            timezone="UTC",
            dst_policy=DSTResolutionPolicy.EARLIER.value,
            status=ScheduleStatus.ACTIVE.value,
            enabled=True,
            misfire_policy=ScheduleMisfirePolicy.RUN_IF_WITHIN_GRACE_PERIOD.value,
            grace_period_seconds=120,
            approval_policy=ScheduleApprovalPolicy.WAIT_FOR_APPROVAL.value,
            next_run_at=now - timedelta(seconds=60),
        )
        db.add(s_grace)
        db.commit()
        res_grace_ok = handler.handle_due_schedule(db, s_grace, now=now)
        assert res_grace_ok.should_execute_once is True

        s_grace.next_run_at = now - timedelta(seconds=600)
        db.commit()
        res_grace_late = handler.handle_due_schedule(db, s_grace, now=now)
        assert res_grace_late.should_execute_once is False
        assert res_grace_late.skipped_recorded is True
    finally:
        db.close()
        dispose_engine()


@pytest.mark.unit
def test_duplicate_claim_prevention_and_controlled_safe_retry(
    isolated_settings: Settings,
) -> None:
    db = _init_db(isolated_settings)
    try:
        registry: ToolRegistry = build_default_tool_registry()
        flaky_tool = _FlakyReadOnlyTool(failures_before_success=2)
        registry.register(flaky_tool)
        registry.sync_to_database(db)

        permissions = PermissionManager(policy_engine=PolicyEngine(require_approval_for_high_risk=True))
        engine = AutomationEngine(
            tool_registry=registry,
            permission_manager=permissions,
            settings=isolated_settings,
        )
        tm = TriggerManager(min_interval_seconds=60)
        validator = ScheduleValidator(
            tool_registry=registry,
            permission_manager=permissions,
            allowed_roots=isolated_settings.resolved_allowed_filesystem_roots,
            trigger_manager=tm,
        )

        sleep_calls: list[float] = []

        async def spy_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)

        executor = ScheduleExecutor(
            automation_engine=engine,
            validator=validator,
            trigger_manager=tm,
            policy=SchedulePolicyEngine(max_retry_limit=5),
            settings=isolated_settings,
            sleep_fn=spy_sleep,
        )

        # 1. Non-destructive flaky read-only tool retries with exponential backoff (5s, 10s) and succeeds
        safe_plan = _make_plan(db, tool_name="flaky_readonly")
        snapshot, _, _ = validator.build_and_validate_snapshot_from_plan(db, safe_plan.id)
        sched = Schedule(
            name="safe-retry-schedule",
            plan_id=safe_plan.id,
            plan_snapshot=snapshot,
            trigger_type=TriggerType.INTERVAL.value,
            trigger_configuration={"minutes": 10},
            timezone="UTC",
            dst_policy=DSTResolutionPolicy.EARLIER.value,
            status=ScheduleStatus.ACTIVE.value,
            enabled=True,
            misfire_policy=ScheduleMisfirePolicy.SKIP.value,
            approval_policy=ScheduleApprovalPolicy.WAIT_FOR_APPROVAL.value,
            max_retries=3,
            retry_backoff_seconds=5,
            next_run_at=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        )
        db.add(sched)
        db.commit()

        tick = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        first_run = asyncio.run(
            executor.execute_schedule_occurrence(
                db,
                sched.id,
                scheduled_time=tick,
                advance_next_run=False,
            )
        )
        assert first_run is not None
        assert first_run.execution_status == ScheduleExecutionStatus.COMPLETED.value
        assert first_run.retry_count == 2
        assert sleep_calls == [5.0, 10.0]
        assert flaky_tool.calls == 3

        # 2. Second claim with identical scheduled_time is blocked cleanly as duplicate
        dup_run = asyncio.run(
            executor.execute_schedule_occurrence(
                db,
                sched.id,
                scheduled_time=tick,
                advance_next_run=False,
            )
        )
        assert dup_run is None

        # 3. Destructive plan pauses for approval & NEVER auto-retries despite max_retries=3
        sleep_calls.clear()
        destructive_plan = _make_plan(
            db,
            tool_name="file_manager",
            parameters={"action": "delete", "source": "artifacts/nonexistent_safe.txt"},
            risk_level=RiskLevel.HIGH,
            policy_decision=PolicyDecision.REQUIRE_APPROVAL,
            requires_approval=True,
        )
        d_snap, _, _ = validator.build_and_validate_snapshot_from_plan(db, destructive_plan.id)
        d_sched = Schedule(
            name="destructive-no-auto-retry",
            plan_id=destructive_plan.id,
            plan_snapshot=d_snap,
            trigger_type=TriggerType.INTERVAL.value,
            trigger_configuration={"minutes": 10},
            timezone="UTC",
            dst_policy=DSTResolutionPolicy.EARLIER.value,
            status=ScheduleStatus.ACTIVE.value,
            enabled=True,
            misfire_policy=ScheduleMisfirePolicy.SKIP.value,
            approval_policy=ScheduleApprovalPolicy.WAIT_FOR_APPROVAL.value,
            max_retries=3,
            retry_backoff_seconds=5,
            next_run_at=tick,
        )
        db.add(d_sched)
        db.commit()

        d_res = asyncio.run(
            executor.execute_schedule_occurrence(
                db,
                d_sched.id,
                scheduled_time=tick,
                advance_next_run=False,
            )
        )
        assert d_res is not None
        assert d_res.execution_status == ScheduleExecutionStatus.AWAITING_APPROVAL.value
        assert sleep_calls == []
    finally:
        db.close()
        dispose_engine()


@pytest.mark.unit
def test_duplicate_scheduler_manager_prevented(isolated_settings: Settings) -> None:
    initialize_database(isolated_settings)
    registry = build_default_tool_registry()
    permissions = PermissionManager(policy_engine=PolicyEngine())
    engine = AutomationEngine(
        tool_registry=registry,
        permission_manager=permissions,
        settings=isolated_settings,
    )

    mgr1 = SchedulerManager(
        automation_engine=engine,
        settings=isolated_settings,
        tool_registry=registry,
        permission_manager=permissions,
    )
    mgr2 = SchedulerManager(
        automation_engine=engine,
        settings=isolated_settings,
        tool_registry=registry,
        permission_manager=permissions,
    )

    async def _exercise() -> None:
        mgr1.start(loop=asyncio.get_running_loop())
        assert mgr1.is_running is True
        with pytest.raises(SchedulerError) as exc:
            mgr2.start(loop=asyncio.get_running_loop())
        assert exc.value.scheduler_error_code == SchedulerErrorCode.SCHEDULER_ALREADY_RUNNING
        mgr1.shutdown()
        assert mgr1.is_running is False
        mgr2.start(loop=asyncio.get_running_loop())
        assert mgr2.is_running is True
        mgr2.shutdown()

    try:
        asyncio.run(_exercise())
    finally:
        mgr1.shutdown()
        mgr2.shutdown()
        dispose_engine()


def _keep_unused_imports_referenced() -> str:
    return ExecutionStatus.COMPLETED.value
