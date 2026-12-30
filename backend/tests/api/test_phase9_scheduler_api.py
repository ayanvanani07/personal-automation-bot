"""End-to-end API, AutomationEngine, approval, restart recovery, AI proposal & WS tests for Phase 9."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.constants import (
    AIPlanStatus,
    ExecutionStatus,
    OrchestrationIntent,
    PlanComplexity,
    PolicyDecision,
    RiskLevel,
    ScheduleExecutionStatus,
    ScheduleStatus,
    TriggerType,
)
from app.database.session import get_session_factory
from app.main import create_app
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.schedule import Schedule, ScheduleExecution
from app.schemas.conversation import ConversationCreate
from app.services import conversation_service


def _seed_validated_plan(
    *,
    tool_name: str = "system_info",
    parameters: dict | None = None,
    risk_level: RiskLevel = RiskLevel.LOW,
    policy_decision: PolicyDecision = PolicyDecision.ALLOW,
    requires_approval: bool = False,
) -> str:
    db = get_session_factory()()
    try:
        conv = conversation_service.create_conversation(
            db, ConversationCreate(title="Phase 9 Schedule Seed")
        )
        plan = AIPlan(
            conversation_id=conv.id,
            intent=(
                OrchestrationIntent.FILE_OPERATION.value
                if requires_approval
                else OrchestrationIntent.SYSTEM_INFORMATION.value
            ),
            confidence=0.96,
            user_request=f"Scheduled {tool_name}",
            summary=f"Run {tool_name}",
            user_explanation="Seeded plan for Phase 9 schedule tests.",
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
                description=f"Execute {tool_name}",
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
        return str(plan.id)
    finally:
        db.close()


@pytest.mark.api
def test_schedule_crud_lifecycle_execution_and_history_preservation(
    api_client: TestClient,
) -> None:
    plan_id = _seed_validated_plan(tool_name="system_info")

    # 1. Validate schedule preview in America/New_York timezone
    val_resp = api_client.post(
        "/api/v1/schedules/validate",
        json={
            "trigger_type": "cron",
            "trigger_configuration": {"cron_expression": "0 9 * * 1-5"},
            "timezone": "America/New_York",
            "dst_policy": "EARLIER",
            "preview_count": 5,
            "plan_id": plan_id,
        },
    )
    assert val_resp.status_code == 200
    val_body = val_resp.json()
    assert val_body["valid"] is True
    assert val_body["timezone"] == "America/New_York"
    assert len(val_body["upcoming_runs"]) == 5
    assert "America/New_York" == val_body["upcoming_runs"][0]["timezone"]

    # 2. Create recurring cron schedule
    create_resp = api_client.post(
        "/api/v1/schedules",
        json={
            "name": "Weekday Morning SysInfo",
            "description": "Collect hardware status every weekday",
            "plan_id": plan_id,
            "trigger_type": "cron",
            "trigger_configuration": {"cron_expression": "0 9 * * 1-5"},
            "timezone": "America/New_York",
            "dst_policy": "EARLIER",
            "misfire_policy": "SKIP",
            "grace_period_seconds": 300,
            "approval_policy": "WAIT_FOR_APPROVAL",
            "max_retries": 1,
            "retry_backoff_seconds": 10,
        },
    )
    assert create_resp.status_code == 201
    sched = create_resp.json()
    schedule_id = sched["id"]
    assert sched["status"] == "ACTIVE"
    assert sched["next_run_local"] is not None

    # 3. Update -> Pause -> Resume -> Disable -> Enable
    upd_resp = api_client.put(
        f"/api/v1/schedules/{schedule_id}",
        json={"description": "Updated description", "timezone": "UTC"},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["timezone"] == "UTC"

    assert api_client.post(f"/api/v1/schedules/{schedule_id}/pause").json()["status"] == "PAUSED"
    assert api_client.post(f"/api/v1/schedules/{schedule_id}/resume").json()["status"] == "ACTIVE"
    assert api_client.post(f"/api/v1/schedules/{schedule_id}/disable").json()["status"] == "DISABLED"
    assert api_client.post(f"/api/v1/schedules/{schedule_id}/enable").json()["status"] == "ACTIVE"

    next_resp = api_client.get(f"/api/v1/schedules/{schedule_id}/next-run?count=3")
    assert next_resp.status_code == 200
    assert len(next_resp.json()["upcoming_runs"]) == 3

    # 4. Execute through real AutomationEngine -> StepExecutor -> ToolRegistry
    trig_resp = api_client.post(f"/api/v1/schedules/{schedule_id}/trigger")
    assert trig_resp.status_code == 200
    trig_body = trig_resp.json()
    assert trig_body["execution_status"] == "COMPLETED"
    execution_id = trig_body["execution_id"]
    assert execution_id is not None

    # Underlying AutomationExecution actually executed tool
    auto_exec = api_client.get(f"/api/v1/executions/{execution_id}")
    assert auto_exec.status_code == 200
    assert auto_exec.json()["status"] == ExecutionStatus.COMPLETED.value

    # 5. Delete schedule MUST preserve ScheduleExecution + AutomationExecution history
    del_resp = api_client.delete(f"/api/v1/schedules/{schedule_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True
    assert del_resp.json()["preserved_executions"] >= 1

    assert api_client.get(f"/api/v1/schedules/{schedule_id}").status_code == 404

    hist_resp = api_client.get("/api/v1/schedules/executions")
    assert hist_resp.status_code == 200
    items = hist_resp.json()["items"]
    matching = [item for item in items if item["execution_id"] == execution_id]
    assert len(matching) == 1
    assert matching[0]["schedule_id"] is None
    assert matching[0]["schedule_name"] == "Weekday Morning SysInfo"
    assert api_client.get(f"/api/v1/executions/{execution_id}").status_code == 200


@pytest.mark.api
def test_one_time_schedule_due_execution_and_websocket_events(
    api_client: TestClient,
) -> None:
    plan_id = _seed_validated_plan(tool_name="system_info")
    soon = (datetime.now(tz=UTC) + timedelta(seconds=30)).isoformat()

    with api_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["event_type"] == "connected"

        create_resp = api_client.post(
            "/api/v1/schedules",
            json={
                "name": "One-Time Hardware Check",
                "plan_id": plan_id,
                "trigger_type": "date",
                "trigger_configuration": {"run_at": soon},
                "timezone": "UTC",
                "misfire_policy": "RUN_IF_WITHIN_GRACE_PERIOD",
                "grace_period_seconds": 300,
            },
        )
        assert create_resp.status_code == 201
        schedule_id = create_resp.json()["id"]

        # Make due within 1 second (normal due tick)
        db = get_session_factory()()
        try:
            row = db.get(Schedule, UUID(schedule_id))
            assert row is not None
            row.next_run_at = datetime.now(tz=UTC) - timedelta(seconds=1)
            db.commit()
        finally:
            db.close()

        due_resp = api_client.post("/api/v1/schedules/trigger-due")
        assert due_resp.status_code == 200
        results = due_resp.json()
        assert len(results) == 1
        assert results[0]["execution_status"] == "COMPLETED"

        # One-time schedule transitions to COMPLETED & disabled automatically
        final_sched = api_client.get(f"/api/v1/schedules/{schedule_id}").json()
        assert final_sched["status"] == "COMPLETED"
        assert final_sched["enabled"] is False
        assert final_sched["next_run_at"] is None

        events_seen: set[str] = set()
        for _ in range(25):
            evt_type = ws.receive_json()["event_type"]
            events_seen.add(evt_type)
            if evt_type == "schedule.execution_completed":
                break
        assert "schedule.created" in events_seen
        assert "schedule.execution_started" in events_seen
        assert "schedule.execution_completed" in events_seen


@pytest.mark.api
def test_approval_policies_revalidation_and_blocked_disabled_tool(
    api_client: TestClient,
    isolated_settings: Settings,
) -> None:
    target_rel = "artifacts/reports/sched_delete_target_p9.txt"
    target_abs: Path = isolated_settings.resolved_allowed_filesystem_roots[0] / target_rel
    target_abs.parent.mkdir(parents=True, exist_ok=True)
    target_abs.write_text("sensitive automated file", encoding="utf-8")

    try:
        high_plan_id = _seed_validated_plan(
            tool_name="file_manager",
            parameters={"action": "delete", "source": target_rel},
            risk_level=RiskLevel.HIGH,
            policy_decision=PolicyDecision.REQUIRE_APPROVAL,
            requires_approval=True,
        )

        # 1. SKIP_IF_APPROVAL_REQUIRED skips execution and leaves file untouched
        skip_sched = api_client.post(
            "/api/v1/schedules",
            json={
                "name": "Skip Risky Cleanup",
                "plan_id": high_plan_id,
                "trigger_type": "interval",
                "trigger_configuration": {"minutes": 15},
                "approval_policy": "SKIP_IF_APPROVAL_REQUIRED",
            },
        ).json()
        skip_exec = api_client.post(f"/api/v1/schedules/{skip_sched['id']}/trigger").json()
        assert skip_exec["execution_status"] == "SKIPPED"
        assert target_abs.exists()

        # 2. WAIT_FOR_APPROVAL pauses execution, creates Approval with expires_at, awaits explicit decision
        wait_sched = api_client.post(
            "/api/v1/schedules",
            json={
                "name": "Approve Before Cleanup",
                "plan_id": high_plan_id,
                "trigger_type": "interval",
                "trigger_configuration": {"minutes": 15},
                "approval_policy": "WAIT_FOR_APPROVAL",
            },
        ).json()
        wait_exec = api_client.post(f"/api/v1/schedules/{wait_sched['id']}/trigger").json()
        assert wait_exec["execution_status"] == "AWAITING_APPROVAL"
        assert target_abs.exists()

        # Pending approval exists with expires_at populated
        approvals = api_client.get("/api/v1/approvals?status=pending").json()["items"]
        assert len(approvals) == 1
        approval = approvals[0]
        assert approval["expires_at"] is not None

        # Approve and resume through existing API
        assert api_client.post(f"/api/v1/approvals/{approval['id']}/approve").status_code == 200
        resumed = api_client.post(
            f"/api/v1/executions/{wait_exec['execution_id']}/resume",
            json={"approval_ids": {}},
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["status"] == "COMPLETED", resumed.json()
        assert not target_abs.exists()

        # ScheduleExecution synced to COMPLETED automatically
        hist = api_client.get(f"/api/v1/schedules/{wait_sched['id']}/executions").json()["items"]
        assert hist[0]["execution_status"] == "COMPLETED"

        # 3. Disabling tool blocks subsequent live revalidation cleanly
        sys_plan_id = _seed_validated_plan(tool_name="system_info")
        sys_sched = api_client.post(
            "/api/v1/schedules",
            json={
                "name": "SysInfo Revalidation Guard",
                "plan_id": sys_plan_id,
                "trigger_type": "interval",
                "trigger_configuration": {"minutes": 10},
            },
        ).json()
        assert api_client.patch("/api/v1/tools/system_info", json={"enabled": False}).status_code == 200

        blocked_run = api_client.post(f"/api/v1/schedules/{sys_sched['id']}/trigger").json()
        assert blocked_run["execution_status"] == "BLOCKED"
        api_client.patch("/api/v1/tools/system_info", json={"enabled": True})
    finally:
        if target_abs.exists():
            target_abs.unlink()


@pytest.mark.api
def test_ai_natural_language_proposal_requires_explicit_confirmation(
    api_client: TestClient,
) -> None:
    responses = iter(
        [
            {
                "requires_clarification": False,
                "clarification_question": None,
                "name": "Weekday System Diagnostics",
                "description": "Gather system information every weekday morning",
                "trigger_type": "cron",
                "trigger_configuration": {"cron_expression": "0 9 * * 1-5"},
                "dst_policy": "EARLIER",
                "misfire_policy": "SKIP",
                "approval_policy": "WAIT_FOR_APPROVAL",
                "task_instruction": "Check system information and OS diagnostics",
            },
            {
                "intent": "SYSTEM_INFORMATION",
                "confidence": 0.94,
                "entities": {},
                "required_parameters": [],
                "missing_parameters": [],
                "requires_clarification": False,
                "clarification_question": None,
                "reasoning": "Read-only system diagnostics requested.",
            },
            {
                "summary": "Collect system information",
                "requires_clarification": False,
                "clarification_question": None,
                "collected_parameters": {},
                "missing_parameters": [],
                "estimated_complexity": "LOW",
                "user_explanation": "Read OS and hardware diagnostics.",
                "steps": [
                    {
                        "step_id": "step_1",
                        "tool_name": "system_info",
                        "description": "Inspect system info",
                        "parameters": {},
                        "depends_on": [],
                        "risk_level": "LOW",
                        "requires_approval": False,
                    }
                ],
            },
        ]
    )

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/chat":
            return httpx2.Response(
                200,
                json={
                    "model": "llama3.2:1b",
                    "message": {"role": "assistant", "content": json.dumps(next(responses))},
                    "done": True,
                },
            )
        return httpx2.Response(404)

    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    assert (
        api_client.put(
            "/api/v1/ai/configuration",
            json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
        ).status_code
        == 200
    )

    prop_resp = api_client.post(
        "/api/v1/schedules/propose",
        json={
            "message": "Check system information every weekday at 9 AM",
            "timezone": "America/New_York",
        },
    )
    assert prop_resp.status_code == 200, prop_resp.text
    proposal = prop_resp.json()
    assert proposal["requires_confirmation"] is True
    assert proposal["requires_clarification"] is False
    assert proposal["draft"]["trigger_type"] == "cron"
    assert len(proposal["upcoming_runs"]) == 5

    # Proposal alone MUST NOT persist any schedule
    assert api_client.get("/api/v1/schedules").json()["summary"]["total_schedules"] == 0

    # Confirm=false rejected safely
    reject_confirm = api_client.post(
        "/api/v1/schedules/confirm",
        json={
            "confirmed": False,
            "name": proposal["draft"]["name"],
            "description": proposal["draft"]["description"],
            "plan_id": proposal["validated_plan"]["id"],
            "trigger_type": proposal["draft"]["trigger_type"],
            "trigger_configuration": proposal["draft"]["trigger_configuration"],
            "timezone": proposal["draft"]["timezone"],
            "dst_policy": proposal["draft"]["dst_policy"],
            "misfire_policy": proposal["draft"]["misfire_policy"],
            "grace_period_seconds": 300,
            "approval_policy": proposal["draft"]["approval_policy"],
            "max_retries": 0,
            "retry_backoff_seconds": 30,
        },
    )
    assert reject_confirm.status_code == 422
    assert api_client.get("/api/v1/schedules").json()["summary"]["total_schedules"] == 0

    # Confirmed=true persists & activates schedule
    accept_confirm = api_client.post(
        "/api/v1/schedules/confirm",
        json={
            "confirmed": True,
            "name": proposal["draft"]["name"],
            "description": proposal["draft"]["description"],
            "plan_id": proposal["validated_plan"]["id"],
            "trigger_type": proposal["draft"]["trigger_type"],
            "trigger_configuration": proposal["draft"]["trigger_configuration"],
            "timezone": proposal["draft"]["timezone"],
            "dst_policy": proposal["draft"]["dst_policy"],
            "misfire_policy": proposal["draft"]["misfire_policy"],
            "grace_period_seconds": 300,
            "approval_policy": proposal["draft"]["approval_policy"],
            "max_retries": 0,
            "retry_backoff_seconds": 30,
        },
    )
    assert accept_confirm.status_code == 201
    assert accept_confirm.json()["status"] == ScheduleStatus.ACTIVE.value


@pytest.mark.api
def test_restart_recovery_closes_interrupted_runs_and_prevents_bursts(
    isolated_settings: Settings,
) -> None:
    app1 = create_app(settings=isolated_settings)
    with TestClient(app1) as client1:
        plan_id = _seed_validated_plan(tool_name="system_info")
        sched = client1.post(
            "/api/v1/schedules",
            json={
                "name": "Restart Recovery Interval",
                "plan_id": plan_id,
                "trigger_type": "interval",
                "trigger_configuration": {"minutes": 10},
                "misfire_policy": "RUN_ONCE_AFTER_RESTART",
            },
        ).json()
        sched_id = sched["id"]

        # Simulate interrupted mid-flight execution + 2 hours of missed interval runs
        db = get_session_factory()()
        try:
            row = db.get(Schedule, UUID(sched_id))
            assert row is not None
            missed_at = datetime.now(tz=UTC) - timedelta(hours=2)
            row.next_run_at = missed_at
            interrupted = ScheduleExecution(
                schedule_id=row.id,
                schedule_name=row.name,
                claim_key=f"{row.id}:interrupted-test",
                scheduled_time=missed_at - timedelta(minutes=10),
                actual_start_time=missed_at - timedelta(minutes=10),
                execution_status=ScheduleExecutionStatus.RUNNING.value,
                retry_count=0,
            )
            db.add(interrupted)
            db.commit()
        finally:
            db.close()

    # Boot app #2 against the SAME persistent SQLite database
    app2 = create_app(settings=isolated_settings)
    with TestClient(app2) as client2:
        report = client2.app.state.scheduler_manager.last_recovery_report  # type: ignore[union-attr]
        assert report.interrupted_executions_closed == 1
        assert report.due_schedules_checked == 1
        assert len(report.catchup_targets) == 1

        # Wait briefly if catchup task completes & verify single catch-up + marked failure (no 12x burst!)
        hist = client2.get(f"/api/v1/schedules/{sched_id}/executions").json()["items"]
        interrupted_rows = [
            item
            for item in hist
            if item["claim_key"].endswith(":interrupted-test")
        ]
        assert len(interrupted_rows) == 1
        assert interrupted_rows[0]["execution_status"] == "FAILED"
        assert "Interrupted by application shutdown" in (
            interrupted_rows[0]["recovery_reason"] or ""
        )
        # No burst of 12 missed 10-minute occurrences in 2 hours
        assert len(hist) <= 2

        updated_sched = client2.get(f"/api/v1/schedules/{sched_id}").json()
        assert updated_sched["trigger_type"] == TriggerType.INTERVAL.value
        next_utc = datetime.fromisoformat(updated_sched["next_run_at"])
        assert next_utc > datetime.now(tz=UTC) - timedelta(seconds=5)
