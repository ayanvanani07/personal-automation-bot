"""Unit & security tests for Phase 6 automation execution state, scheduling, context, and recovery."""

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest

from app.automation.engine import AutomationEngine
from app.automation.exceptions import ExecutionError
from app.automation.execution_context import (
    extract_declared_output_references,
    resolve_step_parameters,
)
from app.automation.execution_result import (
    MAX_STEP_OUTPUT_BYTES,
    sanitize_and_bound_step_output,
)
from app.automation.execution_scheduler import ExecutionScheduler
from app.automation.execution_state import (
    transition_execution_status,
    transition_step_status,
)
from app.core.constants import (
    AIPlanStatus,
    ExecutionErrorCode,
    ExecutionStatus,
    ExecutionStepStatus,
    OrchestrationIntent,
    PlanComplexity,
    PolicyDecision,
    RiskLevel,
    ToolCategory,
)
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.automation_execution import (
    AutomationExecution,
    AutomationExecutionStep,
)
from app.models.conversation import Conversation
from app.models.task import Task
from app.models.task_step import TaskStep
from app.schemas.conversation import ConversationCreate
from app.schemas.tool import ToolUpdate
from app.security.permission_manager import PermissionManager
from app.security.policy_engine import PolicyEngine
from app.services import conversation_service
from app.tools.base.tool_context import ToolContext
from app.tools.base.tool_interface import ToolDefinition, ToolInterface
from app.tools.base.tool_result import ToolResult
from app.tools.registry import ToolRegistry, build_default_tool_registry


class _SlowReadTool(ToolInterface):
    definition = ToolDefinition(
        name="slow_mock_reader",
        description="Simulates a slow read-only check for timeout and cancellation tests.",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {"sleep_seconds": {"type": "number"}},
            "required": [],
        },
    )

    def validate_parameters(self, parameters: dict) -> dict:
        return {"sleep_seconds": float(parameters.get("sleep_seconds", 0.25))}

    def resolve_target(self, parameters: dict, context: ToolContext) -> str:
        return "mock://slow"

    def execute(self, parameters: dict, context: ToolContext) -> ToolResult:
        import time

        time.sleep(float(parameters.get("sleep_seconds", 0.25)))
        return ToolResult(success=True, tool_name=self.definition.name, message="finished", data={"ok": True})


class _FlakyReadTool(ToolInterface):
    definition = ToolDefinition(
        name="flaky_mock_reader",
        description="Fails on first call then succeeds on second call to verify safe retries.",
        category=ToolCategory.SYSTEM,
        default_risk=RiskLevel.LOW,
        requires_approval_by_default=False,
        parameters_schema={
            "type": "object",
            "properties": {},
            "required": [],
        },
    )

    def __init__(self) -> None:
        self.calls = 0

    def validate_parameters(self, parameters: dict) -> dict:
        return {}

    def resolve_target(self, parameters: dict, context: ToolContext) -> str:
        return "mock://flaky"

    def execute(self, parameters: dict, context: ToolContext) -> ToolResult:
        self.calls += 1
        if self.calls == 1:
            return ToolResult(
                success=False,
                tool_name=self.definition.name,
                message="Transient failure on attempt 1",
                error="simulated transient failure",
            )
        return ToolResult(
            success=True,
            tool_name=self.definition.name,
            message="Succeeded on retry",
            data={"attempt": self.calls},
        )


def _create_persisted_plan(
    db_session,
    *,
    steps: list[dict],
    status: AIPlanStatus = AIPlanStatus.VALIDATED,
    is_validated: bool = True,
) -> AIPlan:
    conv: Conversation = conversation_service.create_conversation(
        db_session,
        ConversationCreate(title="Execution Unit Test"),
    )
    plan = AIPlan(
        conversation_id=conv.id,
        intent=OrchestrationIntent.MULTI_STEP_TASK.value,
        confidence=0.95,
        user_request="Run automated steps",
        summary="Unit test execution plan",
        user_explanation="Structured test plan.",
        status=status.value,
        estimated_complexity=PlanComplexity.LOW.value,
        is_validated=is_validated,
    )
    for idx, step_cfg in enumerate(steps, start=1):
        plan.steps.append(
            AIPlanStep(
                step_id=step_cfg["step_id"],
                sequence=idx,
                tool_name=step_cfg["tool_name"],
                description=step_cfg.get("description", f"Step {idx}"),
                parameters=step_cfg.get("parameters", {}),
                depends_on=step_cfg.get("depends_on", []),
                risk_level=step_cfg.get("risk_level", RiskLevel.LOW.value),
                policy_decision=step_cfg.get("policy_decision", PolicyDecision.ALLOW.value),
                requires_approval=step_cfg.get("requires_approval", False),
                validation_status=step_cfg.get("validation_status", "valid"),
            )
        )
    db_session.add(plan)
    db_session.commit()
    db_session.refresh(plan)
    return plan


@pytest.mark.unit
def test_execution_state_transitions_and_step_output_redaction(db_session) -> None:
    conv = conversation_service.create_conversation(db_session, ConversationCreate(title="State Test"))
    plan = _create_persisted_plan(
        db_session,
        steps=[{"step_id": "step_1", "tool_name": "system_info"}],
    )
    task = Task(conversation_id=conv.id, title="T", status="pending", priority=5)
    db_session.add(task)
    db_session.flush()
    t_step = TaskStep(task_id=task.id, sequence=1, name="system_info", status="pending")
    db_session.add(t_step)
    db_session.flush()

    execution = AutomationExecution(
        plan_id=plan.id,
        conversation_id=conv.id,
        task_id=task.id,
        status=ExecutionStatus.CREATED.value,
        total_steps=1,
    )
    exec_step = AutomationExecutionStep(
        execution=execution,
        plan_step_id=plan.steps[0].id,
        task_step_id=t_step.id,
        step_id="step_1",
        sequence=1,
        tool_name="system_info",
        description="Check sys",
        raw_parameters={},
        depends_on=[],
        status=ExecutionStepStatus.PENDING.value,
        risk_level=RiskLevel.LOW.value,
        policy_decision=PolicyDecision.ALLOW.value,
    )
    db_session.add(execution)
    db_session.commit()

    # Invalid jump CREATED -> COMPLETED must fail cleanly
    with pytest.raises(ExecutionError) as exc_info:
        transition_execution_status(execution, ExecutionStatus.COMPLETED)
    assert exc_info.value.execution_error_code == ExecutionErrorCode.INVALID_EXECUTION_STATE

    transition_execution_status(execution, ExecutionStatus.VALIDATING)
    transition_execution_status(execution, ExecutionStatus.READY)
    transition_execution_status(execution, ExecutionStatus.RUNNING)
    transition_execution_status(execution, ExecutionStatus.COMPLETED)
    assert execution.started_at is not None
    assert execution.completed_at is not None

    with pytest.raises(ExecutionError):
        transition_step_status(exec_step, ExecutionStepStatus.SUCCEEDED)

    # Oversized + secret-laden output gets bounded and redacted
    huge_payload = {
        "api_key": "AIzaSyD-fake-secret-value-1234567890123",
        "blob": "x" * (MAX_STEP_OUTPUT_BYTES + 2048),
    }
    bounded = sanitize_and_bound_step_output(
        ToolResult(
            success=True,
            tool_name="system_info",
            message="token=supersecret123 ok",
            data=huge_payload,
        )
    )
    assert "[REDACTED]" in bounded["message"]
    assert bounded["data"]["_truncated"] is True
    assert len(json.dumps(bounded).encode("utf-8")) <= MAX_STEP_OUTPUT_BYTES


@pytest.mark.unit
def test_output_reference_security_and_dag_validation() -> None:
    refs = extract_declared_output_references({"path": "{{step_1.data.target_path}}"})
    assert refs == [("step_1", "data.target_path")]

    # Disallow python expressions or dunder attribute traversal
    with pytest.raises(ExecutionError) as bad_expr:
        extract_declared_output_references({"path": "{{1 + 1}}"})
    assert bad_expr.value.execution_error_code == ExecutionErrorCode.PARAMETER_VALIDATION_FAILED

    with pytest.raises(ExecutionError) as dunder_expr:
        extract_declared_output_references({"path": "{{step_1.__class__.mro}}"})
    assert dunder_expr.value.execution_error_code == ExecutionErrorCode.PARAMETER_VALIDATION_FAILED

    # Reject references to undeclared dependency steps
    with pytest.raises(ExecutionError) as undeclared:
        resolve_step_parameters(
            {"path": "{{step_1.data.path}}"},
            depends_on=[],
            step_outputs={"step_1": {"data": {"path": "safe/a.txt"}}},
        )
    assert undeclared.value.execution_error_code == ExecutionErrorCode.DEPENDENCY_FAILED

    resolved = resolve_step_parameters(
        {"path": "{{step_1.data.path}}"},
        depends_on=["step_1"],
        step_outputs={"step_1": {"data": {"path": "artifacts/reports/out.txt"}}},
    )
    assert resolved == {"path": "artifacts/reports/out.txt"}

    # Circular dependency rejected deterministically
    scheduler = ExecutionScheduler()
    s1 = AutomationExecutionStep(
        execution_id=uuid4(),
        plan_step_id=uuid4(),
        task_step_id=uuid4(),
        step_id="step_1",
        sequence=1,
        tool_name="system_info",
        description="a",
        depends_on=["step_2"],
        risk_level=RiskLevel.LOW.value,
        policy_decision=PolicyDecision.ALLOW.value,
    )
    s2 = AutomationExecutionStep(
        execution_id=uuid4(),
        plan_step_id=uuid4(),
        task_step_id=uuid4(),
        step_id="step_2",
        sequence=2,
        tool_name="resource_monitor",
        description="b",
        depends_on=["step_1"],
        risk_level=RiskLevel.LOW.value,
        policy_decision=PolicyDecision.ALLOW.value,
    )
    with pytest.raises(ExecutionError) as circ:
        scheduler.validate_dependencies([s1, s2])
    assert circ.value.execution_error_code == ExecutionErrorCode.DEPENDENCY_FAILED


@pytest.mark.unit
@pytest.mark.anyio
async def test_engine_timeout_safe_retry_and_startup_recovery(
    db_session,
    isolated_settings,
) -> None:
    registry: ToolRegistry = build_default_tool_registry()
    registry.register(_SlowReadTool())
    flaky_tool = _FlakyReadTool()
    registry.register(flaky_tool)
    registry.sync_to_database(db_session)

    perm_mgr = PermissionManager(policy_engine=PolicyEngine(require_approval_for_high_risk=True))

    # 1. Step timeout is enforced cleanly
    timeout_settings = isolated_settings.model_copy(update={"execution_step_timeout_seconds": 0.05})
    slow_engine = AutomationEngine(
        tool_registry=registry,
        permission_manager=perm_mgr,
        settings=timeout_settings,
    )
    slow_plan = _create_persisted_plan(
        db_session,
        steps=[
            {
                "step_id": "step_1",
                "tool_name": "slow_mock_reader",
                "parameters": {"sleep_seconds": 0.4},
            },
            {
                "step_id": "step_2",
                "tool_name": "system_info",
                "depends_on": ["step_1"],
            },
        ],
    )
    timed_out = await slow_engine.create_execution(db_session, plan_id=slow_plan.id)
    assert timed_out.status == ExecutionStatus.FAILED.value
    assert timed_out.steps[0].status == ExecutionStepStatus.FAILED.value
    assert timed_out.steps[0].error_code == ExecutionErrorCode.EXECUTION_TIMEOUT.value
    assert timed_out.steps[1].status == ExecutionStepStatus.SKIPPED.value

    # 2. Eligible safe failed step can be retried; destructive retry is blocked
    normal_engine = AutomationEngine(
        tool_registry=registry,
        permission_manager=perm_mgr,
        settings=isolated_settings,
    )
    flaky_plan = _create_persisted_plan(
        db_session,
        steps=[{"step_id": "step_1", "tool_name": "flaky_mock_reader"}],
    )
    failed_run = await normal_engine.create_execution(db_session, plan_id=flaky_plan.id)
    assert failed_run.status == ExecutionStatus.FAILED.value
    assert failed_run.steps[0].error_code == ExecutionErrorCode.STEP_EXECUTION_FAILED.value

    retried = await normal_engine.retry_execution(db_session, failed_run.id)
    assert retried.status == ExecutionStatus.COMPLETED.value
    assert retried.steps[0].retry_count == 1
    assert retried.steps[0].output_data["data"]["attempt"] == 2

    # 3. Startup recovery reconciles mid-flight RUNNING destructive runs without auto-retrying
    destructive_plan = _create_persisted_plan(
        db_session,
        steps=[
            {"step_id": "step_1", "tool_name": "system_info"},
            {
                "step_id": "step_2",
                "tool_name": "file_writer",
                "parameters": {"path": "artifacts/reports/crash.txt", "content": "x", "mode": "overwrite"},
                "risk_level": RiskLevel.HIGH.value,
                "policy_decision": PolicyDecision.REQUIRE_APPROVAL.value,
                "requires_approval": True,
            },
        ],
    )
    interrupted_exec = await normal_engine.create_execution(
        db_session,
        plan_id=destructive_plan.id,
        auto_start=False,
    )
    # Simulate an unexpected crash mid-step_2 while step_1 had already succeeded
    interrupted_exec.status = ExecutionStatus.RUNNING.value
    interrupted_exec.active_lock_token = "crashed-lock"
    interrupted_exec.completed_steps = 1
    interrupted_exec.steps[0].status = ExecutionStepStatus.SUCCEEDED.value
    interrupted_exec.steps[1].status = ExecutionStepStatus.RUNNING.value
    db_session.commit()

    recovered = normal_engine.recover_interrupted_executions(db_session)
    assert len(recovered) == 1
    rec = recovered[0]
    assert rec.status == ExecutionStatus.PARTIALLY_COMPLETED.value
    assert rec.active_lock_token is None
    assert rec.steps[0].status == ExecutionStepStatus.SUCCEEDED.value
    assert rec.steps[1].status == ExecutionStepStatus.FAILED.value
    assert rec.steps[1].error_code == ExecutionErrorCode.EXECUTION_INTERRUPTED.value
    assert rec.recovery_note is not None

    with pytest.raises(ExecutionError) as retry_err:
        await normal_engine.retry_execution(db_session, rec.id)
    assert retry_err.value.execution_error_code == ExecutionErrorCode.RETRY_NOT_ALLOWED


@pytest.mark.unit
@pytest.mark.anyio
async def test_concurrent_cancellation_and_disabled_tool_recheck(
    db_session,
    isolated_settings,
) -> None:
    registry: ToolRegistry = build_default_tool_registry()
    registry.register(_SlowReadTool())
    registry.sync_to_database(db_session)
    perm_mgr = PermissionManager(policy_engine=PolicyEngine(require_approval_for_high_risk=True))
    engine = AutomationEngine(
        tool_registry=registry,
        permission_manager=perm_mgr,
        settings=isolated_settings,
    )

    plan = _create_persisted_plan(
        db_session,
        steps=[
            {"step_id": "step_1", "tool_name": "slow_mock_reader", "parameters": {"sleep_seconds": 0.15}},
            {"step_id": "step_2", "tool_name": "system_info", "depends_on": ["step_1"]},
        ],
    )
    execution = await engine.create_execution(db_session, plan_id=plan.id, auto_start=False)

    # Start running in background task then cancel mid-run
    run_task = asyncio.create_task(engine.resume_execution(db_session, execution.id))
    await asyncio.sleep(0.03)
    await engine.cancel_execution(db_session, execution.id, reason="User pressed stop")
    final_exec = await run_task

    assert final_exec.status == ExecutionStatus.CANCELLED.value
    assert final_exec.steps[1].status == ExecutionStepStatus.CANCELLED.value

    # Disabling a tool after plan validation still blocks at execution revalidation
    registry.update_record(db_session, "system_info", ToolUpdate(enabled=False))
    blocked_plan = _create_persisted_plan(
        db_session,
        steps=[{"step_id": "step_1", "tool_name": "system_info"}],
    )
    with pytest.raises(ExecutionError) as disabled_err:
        await engine.create_execution(db_session, plan_id=blocked_plan.id)
    assert disabled_err.value.execution_error_code == ExecutionErrorCode.TOOL_DISABLED


@pytest.mark.unit
def test_ai_layer_has_zero_direct_execution_imports() -> None:
    ai_root = Path(__file__).resolve().parents[2] / "app" / "ai"
    forbidden = ("app.automation", "app.tools", "execute_authorized", "AutomationEngine")
    for py_file in ai_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in text, f"Forbidden execution token '{token}' found in {py_file}"
