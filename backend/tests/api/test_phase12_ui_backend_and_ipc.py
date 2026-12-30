"""Phase 12 API, terminal deletion, Electron security, and UI design-token compliance tests."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.constants import (
    AIPlanStatus,
    ExecutionStatus,
    OrchestrationIntent,
    PlanComplexity,
    PolicyDecision,
    RiskLevel,
)
from app.database.session import get_session_factory
from app.models.ai_plan import AIPlan, AIPlanStep
from app.models.automation_execution import AutomationExecution
from app.models.execution_log import ExecutionLog
from app.models.task import Task
from app.schemas.conversation import ConversationCreate, MessageCreate
from app.services import conversation_service

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.api
def test_clear_and_delete_conversation_lifecycle(api_client: TestClient) -> None:
    """Clearing strips messages; deleting removes unexecuted threads or archives executed ones."""
    db = get_session_factory()()
    try:
        conv_unexecuted = conversation_service.create_conversation(
            db, ConversationCreate(title="Temporary Chat")
        )
        conversation_service.add_message(
            db,
            conv_unexecuted.id,
            MessageCreate(role="user", content="Hello assistant"),
        )
        conversation_service.add_message(
            db,
            conv_unexecuted.id,
            MessageCreate(role="assistant", content="Hi there"),
        )

        conv_executed = conversation_service.create_conversation(
            db, ConversationCreate(title="Executed Chat")
        )
        conversation_service.add_message(
            db,
            conv_executed.id,
            MessageCreate(role="user", content="Check info"),
        )
        plan = AIPlan(
            conversation_id=conv_executed.id,
            intent=OrchestrationIntent.SYSTEM_INFORMATION.value,
            confidence=0.95,
            user_request="Check info",
            summary="Check host metrics",
            user_explanation="Read host telemetry.",
            status=AIPlanStatus.VALIDATED.value,
            estimated_complexity=PlanComplexity.LOW.value,
            is_validated=True,
        )
        plan.steps.append(
            AIPlanStep(
                step_id="step_1",
                sequence=1,
                tool_name="system_info",
                description="Inspect host metrics",
                parameters={"scope": "summary"},
                depends_on=[],
                risk_level=RiskLevel.LOW.value,
                policy_decision=PolicyDecision.ALLOW.value,
                requires_approval=False,
                validation_status="valid",
            )
        )
        db.add(plan)
        task = Task(
            conversation_id=conv_executed.id,
            title="Check info task",
            description="Telemetry check",
            status="completed",
            priority=1,
        )
        db.add(task)
        db.flush()
        db.add(
            AutomationExecution(
                plan_id=plan.id,
                conversation_id=conv_executed.id,
                task_id=task.id,
                status=ExecutionStatus.COMPLETED.value,
                total_steps=1,
                completed_steps=1,
                failed_steps=0,
                skipped_steps=0,
            )
        )
        db.commit()
        unexecuted_id = str(conv_unexecuted.id)
        executed_id = str(conv_executed.id)
    finally:
        db.close()

    clear_resp = api_client.post(f"/api/v1/conversations/{unexecuted_id}/clear")
    assert clear_resp.status_code == 200
    assert clear_resp.json()["cleared"] is True
    assert clear_resp.json()["deleted_messages"] == 2

    msgs_after = api_client.get(f"/api/v1/conversations/{unexecuted_id}/messages")
    assert msgs_after.status_code == 200
    assert msgs_after.json()["total"] == 0

    del_unexecuted = api_client.delete(f"/api/v1/conversations/{unexecuted_id}")
    assert del_unexecuted.status_code == 200
    assert del_unexecuted.json()["deleted"] is True
    assert del_unexecuted.json()["archived"] is False

    del_executed = api_client.delete(f"/api/v1/conversations/{executed_id}")
    assert del_executed.status_code == 200
    assert del_executed.json()["deleted"] is False
    assert del_executed.json()["archived"] is True


@pytest.mark.api
def test_delete_terminal_execution_preserves_audit_logs_and_blocks_active_run(
    api_client: TestClient,
) -> None:
    """Only terminal executions can be removed; active runs fail cleanly and audit logs remain."""
    db = get_session_factory()()
    try:
        conv = conversation_service.create_conversation(
            db, ConversationCreate(title="Execution Retention Check")
        )
        plan_running = AIPlan(
            conversation_id=conv.id,
            intent=OrchestrationIntent.SYSTEM_INFORMATION.value,
            confidence=0.95,
            user_request="Check metrics running",
            summary="Metrics check 1",
            user_explanation="Safe check 1.",
            status=AIPlanStatus.VALIDATED.value,
            estimated_complexity=PlanComplexity.LOW.value,
            is_validated=True,
        )
        plan_completed = AIPlan(
            conversation_id=conv.id,
            intent=OrchestrationIntent.SYSTEM_INFORMATION.value,
            confidence=0.95,
            user_request="Check metrics completed",
            summary="Metrics check 2",
            user_explanation="Safe check 2.",
            status=AIPlanStatus.VALIDATED.value,
            estimated_complexity=PlanComplexity.LOW.value,
            is_validated=True,
        )
        db.add(plan_running)
        db.add(plan_completed)
        task_running = Task(
            conversation_id=conv.id,
            title="Running retention test",
            description="Running audit test",
            status="running",
            priority=1,
        )
        task_completed = Task(
            conversation_id=conv.id,
            title="Completed retention test",
            description="Completed audit test",
            status="completed",
            priority=1,
        )
        db.add(task_running)
        db.add(task_completed)
        db.flush()

        running_exec = AutomationExecution(
            plan_id=plan_running.id,
            conversation_id=conv.id,
            task_id=task_running.id,
            status=ExecutionStatus.RUNNING.value,
            total_steps=1,
            completed_steps=0,
            failed_steps=0,
            skipped_steps=0,
        )
        completed_exec = AutomationExecution(
            plan_id=plan_completed.id,
            conversation_id=conv.id,
            task_id=task_completed.id,
            status=ExecutionStatus.COMPLETED.value,
            total_steps=1,
            completed_steps=1,
            failed_steps=0,
            skipped_steps=0,
        )
        db.add(running_exec)
        db.add(completed_exec)
        db.add(
            ExecutionLog(
                task_id=task_completed.id,
                level="INFO",
                event_type="execution.completed",
                message="Audit log row preserved beyond execution delete",
            )
        )
        db.commit()
        running_id = str(running_exec.id)
        completed_id = str(completed_exec.id)
    finally:
        db.close()

    conflict_resp = api_client.delete(f"/api/v1/executions/{running_id}")
    assert conflict_resp.status_code == 422

    ok_resp = api_client.delete(f"/api/v1/executions/{completed_id}")
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"deleted": True, "execution_id": completed_id}

    logs_resp = api_client.get("/api/v1/logs?limit=20&offset=0")
    assert logs_resp.status_code == 200
    messages = [entry["message"] for entry in logs_resp.json()["items"]]
    assert "Audit log row preserved beyond execution delete" in messages

    tasks_resp = api_client.get("/api/v1/tasks?limit=20&offset=0")
    assert tasks_resp.status_code == 200
    assert tasks_resp.json()["total"] >= 1


@pytest.mark.unit
def test_electron_security_hardening_and_monochrome_css_tokens() -> None:
    """Verify Electron BrowserWindow hardening, IPC sender checks, and zero CSS color leaks."""
    window_ts = (REPO_ROOT / "desktop" / "electron" / "main" / "window.ts").read_text(
        encoding="utf-8"
    )
    assert "contextIsolation: true" in window_ts
    assert "nodeIntegration: false" in window_ts
    assert "sandbox: true" in window_ts
    assert "webSecurity: true" in window_ts
    assert "will-navigate" in window_ts
    assert "setWindowOpenHandler" in window_ts

    bridge_ts = (REPO_ROOT / "desktop" / "electron" / "preload" / "api-bridge.ts").read_text(
        encoding="utf-8"
    )
    assert "ALLOWED_MENU_COMMANDS" in bridge_ts
    assert "removeListener" in bridge_ts

    for handler_name in ("app-handlers.ts", "system-handlers.ts"):
        content = (REPO_ROOT / "desktop" / "electron" / "ipc" / handler_name).read_text(
            encoding="utf-8"
        )
        assert "assertTrustedIpcSender(event)" in content

    color_pattern = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")
    css_root = REPO_ROOT / "desktop" / "src"
    offenders: list[str] = []
    for css_file in css_root.rglob("*.css"):
        if css_file.name == "variables.css":
            continue
        text = css_file.read_text(encoding="utf-8")
        if color_pattern.search(text):
            offenders.append(str(css_file.relative_to(REPO_ROOT)))
    assert offenders == [], f"Hardcoded CSS colors found outside variables.css: {offenders}"
