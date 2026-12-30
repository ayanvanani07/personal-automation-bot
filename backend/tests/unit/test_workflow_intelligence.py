"""Comprehensive unit tests for Phase 11 Workflow Intelligence & AI context isolation."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.ai.orchestration.plan_validator import PlanValidator
from app.ai.orchestration.prompt_manager import PromptManager
from app.ai.orchestration.schemas import ConversationContextSnapshot
from app.core.config import Settings
from app.core.constants import (
    AIPlanStatus,
    ConversationStatus,
    ExecutionStatus,
    ExecutionStepStatus,
    OrchestrationIntent,
    PlanComplexity,
    PolicyDecision,
    RiskLevel,
    TaskStatus,
    TaskStepStatus,
    WorkflowFeedbackRating,
    WorkflowRecommendationStatus,
)
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.automation_execution import AutomationExecution, AutomationExecutionStep
from app.models.conversation import Conversation
from app.models.task import Task
from app.models.task_step import TaskStep
from app.security.permission_manager import PermissionManager
from app.security.policy_engine import PolicyEngine
from app.services.orchestration_ports import (
    PermissionSecurityEvaluator,
    RegistryToolCatalogAdapter,
)
from app.tools.registry import build_default_tool_registry
from app.utils.datetime_utils import utc_now
from app.workflow_intelligence import WorkflowAnalyzer, WorkflowIntelligenceError
from app.workflow_intelligence.schemas import (
    RecommendationAcceptRequest,
    RecommendationDismissRequest,
    WorkflowFeedbackCreateRequest,
)


def _seed_completed_execution(
    db_session: Session,
    *,
    summary: str,
    steps_spec: list[tuple[str, dict[str, object]]],
    status: ExecutionStatus = ExecutionStatus.COMPLETED,
    offset_minutes: int = 0,
) -> AutomationExecution:
    now = utc_now() - timedelta(minutes=offset_minutes)
    conv = Conversation(title=summary[:80], status=ConversationStatus.ACTIVE.value)
    db_session.add(conv)
    db_session.flush()

    plan = AIPlan(
        conversation_id=conv.id,
        intent=OrchestrationIntent.SYSTEM_INFORMATION.value,
        confidence=0.95,
        user_request=summary,
        summary=summary,
        user_explanation=summary,
        status=AIPlanStatus.VALIDATED.value,
        estimated_complexity=PlanComplexity.LOW.value,
        is_validated=True,
    )
    db_session.add(plan)
    db_session.flush()

    task = Task(conversation_id=conv.id, title=summary, status=TaskStatus.COMPLETED.value, priority=5)
    db_session.add(task)
    db_session.flush()

    execution = AutomationExecution(
        plan_id=plan.id,
        conversation_id=conv.id,
        task_id=task.id,
        status=status.value,
        total_steps=len(steps_spec),
        completed_steps=len(steps_spec) if status == ExecutionStatus.COMPLETED else 0,
        failed_steps=1 if status == ExecutionStatus.FAILED else 0,
        skipped_steps=0,
        started_at=now,
        completed_at=now + timedelta(milliseconds=120),
    )
    db_session.add(execution)
    db_session.flush()

    for idx, (tool_name, params) in enumerate(steps_spec, start=1):
        sid = f"step_{idx}"
        pstep = AIPlanStep(
            plan_id=plan.id,
            step_id=sid,
            sequence=idx,
            tool_name=tool_name,
            description=f"Run {tool_name}",
            parameters=params,
            depends_on=[] if idx == 1 else [f"step_{idx - 1}"],
            risk_level=RiskLevel.LOW.value,
            policy_decision=PolicyDecision.ALLOW.value,
            requires_approval=False,
            validation_status="valid",
        )
        tstep = TaskStep(
            task_id=task.id,
            sequence=idx,
            name=tool_name,
            status=TaskStepStatus.COMPLETED.value,
            input_data=params,
        )
        db_session.add(pstep)
        db_session.add(tstep)
        db_session.flush()

        estep = AutomationExecutionStep(
            execution_id=execution.id,
            plan_step_id=pstep.id,
            task_step_id=tstep.id,
            step_id=sid,
            sequence=idx,
            tool_name=tool_name,
            description=f"Run {tool_name}",
            raw_parameters=params,
            resolved_parameters=params,
            depends_on=pstep.depends_on,
            status=(
                ExecutionStepStatus.SUCCEEDED.value
                if status == ExecutionStatus.COMPLETED
                else ExecutionStepStatus.FAILED.value
            ),
            risk_level=RiskLevel.LOW.value,
            policy_decision=PolicyDecision.ALLOW.value,
            requires_approval=False,
            is_destructive=False,
            duration_ms=45.0,
            error_message="Mock failure" if status == ExecutionStatus.FAILED else None,
        )
        db_session.add(estep)

    db_session.commit()
    return execution


@pytest.mark.unit
def test_pattern_detection_grounded_recommendations_and_feedback(
    db_session: Session,
    isolated_settings: Settings,
) -> None:
    tool_reg = build_default_tool_registry()
    tool_reg.sync_to_database(db_session)
    validator = PlanValidator(
        tool_catalog=RegistryToolCatalogAdapter(tool_reg),
        security_evaluator=PermissionSecurityEvaluator(
            PermissionManager(policy_engine=PolicyEngine())
        ),
        allowed_roots=isolated_settings.resolved_allowed_filesystem_roots,
    )
    analyzer = WorkflowAnalyzer(settings=isolated_settings, plan_validator=validator)

    # Seed two repeated multi-step runs + ONE completely unrelated run
    exec_1 = _seed_completed_execution(
        db_session,
        summary="Morning Health & Resource Check",
        steps_spec=[("system_info", {}), ("resource_monitor", {})],
        offset_minutes=20,
    )
    exec_2 = _seed_completed_execution(
        db_session,
        summary="Morning Health & Resource Check",
        steps_spec=[("system_info", {}), ("resource_monitor", {})],
        offset_minutes=10,
    )
    # Single unrelated run — must NOT merge or trigger fake pattern
    _seed_completed_execution(
        db_session,
        summary="Inspect running processes",
        steps_spec=[("process_manager", {"action": "list"})],
        offset_minutes=5,
    )

    summary = analyzer.analyze_recent_executions(db_session)
    assert summary["patterns_count"] == 1

    patterns = analyzer.list_patterns(db_session)
    assert len(patterns) == 1
    assert patterns[0].execution_count == 2
    assert patterns[0].success_count == 2
    assert patterns[0].workflow_definition["tools"] == ["system_info", "resource_monitor"]

    # Grounded recommendation created referencing real counts (never duplicated on second pass!)
    recs = analyzer.list_recommendations(db_session, status=WorkflowRecommendationStatus.PENDING)
    assert len(recs) >= 1
    rec_count_initial = len(recs)
    reusable_rec = next(r for r in recs if r.recommendation_type.value == "reusable_workflow")
    assert "2 times" in reusable_rec.reason
    assert "100.0%" in reusable_rec.reason

    analyzer.analyze_recent_executions(db_session)
    recs_after = analyzer.list_recommendations(db_session, status=WorkflowRecommendationStatus.PENDING)
    assert len(recs_after) == rec_count_initial

    # Dismissing scheduled recommendation suppresses regeneration cleanly
    other_recs = [r for r in recs_after if r.id != reusable_rec.id]
    if other_recs:
        analyzer.dismiss_recommendation(
            db_session,
            other_recs[0].id,
            RecommendationDismissRequest(reason="Not needed automatically"),
        )
        analyzer.analyze_recent_executions(db_session)
        refreshed = analyzer.list_recommendations(db_session)
        dismissed_copy = next(r for r in refreshed if r.id == other_recs[0].id)
        assert dismissed_copy.status == WorkflowRecommendationStatus.DISMISSED

    # Accepting reusable workflow recommendation persists validated Workflow WITHOUT auto-executing
    accepted = analyzer.accept_recommendation(
        db_session,
        reusable_rec.id,
        RecommendationAcceptRequest(workflow_name="Daily Diagnostics"),
    )
    assert accepted.status == WorkflowRecommendationStatus.ACCEPTED
    assert accepted.workflow_id is not None

    workflows = analyzer.list_workflows(db_session)
    assert len(workflows) == 1
    assert workflows[0].name == "Daily Diagnostics"

    # Submit feedback tied cleanly to execution and pattern without mutating security
    fb = analyzer.submit_feedback(
        db_session,
        WorkflowFeedbackCreateRequest(
            execution_id=exec_2.id,
            user_rating=WorkflowFeedbackRating.SUCCESSFUL,
            feedback_text="Fast diagnostics routine",
        ),
    )
    assert fb.workflow_pattern_id == patterns[0].id
    assert exec_1.id != exec_2.id

    analytics = analyzer.get_analytics(db_session)
    assert analytics.total_executions == 3
    assert analytics.total_patterns_detected == 1
    assert analytics.total_reusable_workflows == 1
    assert analytics.feedback_count == 1
    assert analytics.feedback_breakdown["successful"] == 1

    # Invalid ID raises normalized WorkflowIntelligenceError
    with pytest.raises(WorkflowIntelligenceError):
        analyzer.get_pattern(db_session, uuid4())


@pytest.mark.unit
def test_prompt_manager_enforces_instruction_priority_over_memory() -> None:
    prompts = PromptManager()
    snapshot = ConversationContextSnapshot(
        recent_messages=[],
        collected_parameters={},
        available_tools=[],
        memory_context=[
            {
                "category": "project_memory",
                "title": "Workspace path",
                "content": "Stored workspace is D:\\old-folder",
                "untrusted_source": False,
            }
        ],
        workflow_context=[
            {"name": "Daily Check", "description": "System info", "tools": ["system_info"], "success_rate": 1.0}
        ],
        active_provider_id="ollama",
        active_model_id="qwen2.5:7b-instruct",
    )
    sys_prompt, usr_prompt = prompts.build_intent_prompts(
        user_message="Use D:\\new-folder instead",
        context=snapshot,
    )
    assert "Current explicit instructions in <user_request_data> ALWAYS take priority over stored memories" in sys_prompt
    assert "<memory_context_data>" in usr_prompt
    assert "<workflow_context_data>" in usr_prompt
    assert "old-folder" in usr_prompt
    assert "new-folder" in usr_prompt
