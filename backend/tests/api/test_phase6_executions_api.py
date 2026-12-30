"""API & WebSocket end-to-end tests for Phase 6 secure automation executions."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core.constants import (
    AIPlanStatus,
    ExecutionErrorCode,
    OrchestrationIntent,
    PlanComplexity,
    PolicyDecision,
    RiskLevel,
)
from app.database.session import get_session_factory
from app.models.ai_plan import AIPlan, AIPlanStep
from app.schemas.approval import ApprovalCreate
from app.schemas.conversation import ConversationCreate
from app.schemas.task import TaskCreate
from app.schemas.tool import ToolUpdate
from app.services import approval_service, conversation_service, task_service


def _seed_plan(
    steps: list[dict],
    *,
    status: AIPlanStatus = AIPlanStatus.VALIDATED,
    is_validated: bool = True,
) -> tuple[str, str]:
    db = get_session_factory()()
    try:
        conv = conversation_service.create_conversation(db, ConversationCreate(title="API Exec Plan"))
        plan = AIPlan(
            conversation_id=conv.id,
            intent=OrchestrationIntent.MULTI_STEP_TASK.value,
            confidence=0.94,
            user_request="API test request",
            summary="API execution test plan",
            user_explanation="Safe test plan.",
            status=status.value,
            estimated_complexity=PlanComplexity.MEDIUM.value,
            is_validated=is_validated,
        )
        for idx, cfg in enumerate(steps, start=1):
            plan.steps.append(
                AIPlanStep(
                    step_id=cfg["step_id"],
                    sequence=idx,
                    tool_name=cfg["tool_name"],
                    description=cfg.get("description", f"Step {idx}"),
                    parameters=cfg.get("parameters", {}),
                    depends_on=cfg.get("depends_on", []),
                    risk_level=cfg.get("risk_level", RiskLevel.LOW.value),
                    policy_decision=cfg.get("policy_decision", PolicyDecision.ALLOW.value),
                    requires_approval=cfg.get("requires_approval", False),
                    validation_status=cfg.get("validation_status", "valid"),
                )
            )
        db.add(plan)
        db.commit()
        return str(plan.id), str(conv.id)
    finally:
        db.close()


@pytest.mark.api
def test_execution_lifecycle_dependencies_outputs_logs_and_websocket(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]

    responses = iter(
        [
            {
                "intent": "SYSTEM_INFORMATION",
                "confidence": 0.96,
                "entities": {},
                "required_parameters": [],
                "missing_parameters": [],
                "requires_clarification": False,
                "clarification_question": None,
                "reasoning": "Read host info and metrics.",
            },
            {
                "summary": "Read system info and metrics",
                "requires_clarification": False,
                "clarification_question": None,
                "collected_parameters": {},
                "missing_parameters": [],
                "estimated_complexity": "LOW",
                "user_explanation": "Run system_info then resource_monitor.",
                "steps": [
                    {
                        "step_id": "step_1",
                        "tool_name": "system_info",
                        "description": "Gather OS details",
                        "parameters": {},
                        "depends_on": [],
                    },
                    {
                        "step_id": "step_2",
                        "tool_name": "resource_monitor",
                        "description": "Gather RAM metrics",
                        "parameters": {},
                        "depends_on": ["step_1"],
                    },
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

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
    )

    with api_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["event_type"] == "connected"

        # 1. Generate validated plan via Phase 5 chat endpoint (no execution yet)
        chat_res = api_client.post(
            "/api/v1/ai/chat",
            json={"message": "Inspect system info and RAM metrics."},
        )
        assert chat_res.status_code == 200
        plan_id = chat_res.json()["plan"]["id"]

        # Drain AI events from queue
        for _ in range(5):
            ws.receive_json()

        # 2. Create & execute validated plan via Phase 6 endpoint
        exec_res = api_client.post(
            "/api/v1/executions",
            json={"plan_id": plan_id, "auto_start": True},
        )
        assert exec_res.status_code == 201
        body = exec_res.json()
        assert body["status"] == "COMPLETED"
        assert body["total_steps"] == 2
        assert body["completed_steps"] == 2
        assert len(body["steps"]) == 2
        assert body["steps"][0]["status"] == "SUCCEEDED"
        assert body["steps"][1]["status"] == "SUCCEEDED"
        execution_id = body["id"]

        # Duplicate execution request for same plan returns 409 EXECUTION_ALREADY_EXISTS
        dup_res = api_client.post(
            "/api/v1/executions",
            json={"plan_id": plan_id},
        )
        assert dup_res.status_code == 409
        assert dup_res.json()["error"] == ExecutionErrorCode.EXECUTION_ALREADY_EXISTS.value

        # Check WebSocket broadcast events across AI planning and execution completion
        ws_events: list[str] = []
        for _ in range(25):
            msg = ws.receive_json()
            ws_events.append(msg["event_type"])
            if msg["event_type"] == "execution.completed":
                break
        assert "execution.created" in ws_events
        assert "execution.started" in ws_events
        assert "execution.completed" in ws_events

    # Inspect GET endpoints and logs
    assert api_client.get(f"/api/v1/executions/{execution_id}").status_code == 200
    assert len(api_client.get(f"/api/v1/executions/{execution_id}/steps").json()) == 2
    list_res = api_client.get("/api/v1/executions", params={"plan_id": plan_id})
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1

    logs_res = api_client.get(f"/api/v1/executions/{execution_id}/logs")
    assert logs_res.status_code == 200
    assert logs_res.json()["total"] >= 3


@pytest.mark.api
def test_execution_dependency_output_passing_and_approval_single_use_enforcement(
    api_client: TestClient,
) -> None:
    # Chain: create file -> read back output referencing {{step_1.data.path}} -> overwrite file (HIGH risk approval)
    plan_id, _ = _seed_plan(
        [
            {
                "step_id": "step_1",
                "tool_name": "file_writer",
                "parameters": {
                    "path": "artifacts/reports/phase6-chain.txt",
                    "content": "initial-content",
                    "mode": "create",
                },
            },
            {
                "step_id": "step_2",
                "tool_name": "file_reader",
                "parameters": {"path": "{{step_1.data.path}}"},
                "depends_on": ["step_1"],
            },
            {
                "step_id": "step_3",
                "tool_name": "file_writer",
                "parameters": {
                    "path": "artifacts/reports/phase6-chain.txt",
                    "content": "updated-after-approval",
                    "mode": "overwrite",
                },
                "depends_on": ["step_2"],
                "risk_level": RiskLevel.HIGH.value,
                "policy_decision": PolicyDecision.REQUIRE_APPROVAL.value,
                "requires_approval": True,
            },
        ]
    )

    # First run pauses cleanly when reaching step_3, after completing steps 1 & 2
    run1 = api_client.post("/api/v1/executions", json={"plan_id": plan_id, "auto_start": True})
    assert run1.status_code == 201
    data1 = run1.json()
    assert data1["status"] == "AWAITING_APPROVAL"
    assert data1["completed_steps"] == 2
    assert data1["steps"][0]["status"] == "SUCCEEDED"
    assert data1["steps"][1]["status"] == "SUCCEEDED"
    assert "initial-content" in data1["steps"][1]["output_data"]["data"]["content"]
    assert data1["steps"][2]["status"] == "AWAITING_APPROVAL"
    approval_id = data1["steps"][2]["approval_id"]
    assert approval_id is not None

    # Attempting to resume BEFORE user approves still pauses cleanly at AWAITING_APPROVAL
    still_waiting = api_client.post(f"/api/v1/executions/{data1['id']}/resume", json={})
    assert still_waiting.status_code == 200
    assert still_waiting.json()["status"] == "AWAITING_APPROVAL"

    # Malicious attempt to pass an approval belonging to another task gets BLOCKED cleanly
    db = get_session_factory()()
    try:
        foreign_task = task_service.create_task(db, TaskCreate(title="Foreign task"))
        foreign_app = approval_service.create_approval_request(
            db,
            ApprovalCreate(
                task_id=foreign_task.id,
                action_type="file_writer",
                target=data1["steps"][2]["resolved_parameters"]["path"],
                parameters_snapshot=data1["steps"][2]["resolved_parameters"],
            ),
        )
        approval_service.approve_request(db, foreign_app.id)
        foreign_app_id = str(foreign_app.id)
    finally:
        db.close()

    # Wait: test cross-task attack on a dedicated execution so first execution stays cleanly resumable
    bad_plan_id, _ = _seed_plan(
        [
            {
                "step_id": "step_1",
                "tool_name": "file_writer",
                "parameters": {
                    "path": "artifacts/reports/phase6-chain.txt",
                    "content": "updated-after-approval",
                    "mode": "overwrite",
                },
                "risk_level": RiskLevel.HIGH.value,
                "policy_decision": PolicyDecision.REQUIRE_APPROVAL.value,
                "requires_approval": True,
            }
        ]
    )
    attack_run = api_client.post(
        "/api/v1/executions",
        json={"plan_id": bad_plan_id, "approval_ids": {"step_1": foreign_app_id}},
    )
    assert attack_run.status_code == 201
    assert attack_run.json()["status"] == "BLOCKED"
    assert attack_run.json()["steps"][0]["error_code"] == ExecutionErrorCode.APPROVAL_INVALID.value

    # Approve the legitimate approval and resume
    assert api_client.post(f"/api/v1/approvals/{approval_id}/approve").status_code == 200
    resumed = api_client.post(f"/api/v1/executions/{data1['id']}/resume", json={})
    assert resumed.status_code == 200
    resumed_body = resumed.json()
    assert resumed_body["status"] == "COMPLETED"
    assert resumed_body["steps"][2]["status"] == "SUCCEEDED"
    assert resumed_body["steps"][2]["approval_consumed"] is True

    # Verify approval was atomically marked consumed
    approval_record = api_client.get(f"/api/v1/approvals/{approval_id}").json()
    assert approval_record["consumed_at"] is not None

    # Replay attempt using that already-consumed approval on a new execution fails closed
    replay_plan_id, _ = _seed_plan(
        [
            {
                "step_id": "step_1",
                "tool_name": "file_writer",
                "parameters": {
                    "path": "artifacts/reports/phase6-chain.txt",
                    "content": "updated-after-approval",
                    "mode": "overwrite",
                },
                "risk_level": RiskLevel.HIGH.value,
                "policy_decision": PolicyDecision.REQUIRE_APPROVAL.value,
                "requires_approval": True,
            }
        ]
    )
    replay_run = api_client.post(
        "/api/v1/executions",
        json={"plan_id": replay_plan_id, "approval_ids": {"step_1": approval_id}},
    )
    assert replay_run.status_code == 201
    assert replay_run.json()["status"] == "BLOCKED"
    assert (
        replay_run.json()["steps"][0]["error_code"]
        == ExecutionErrorCode.APPROVAL_ALREADY_CONSUMED.value
    )

    # Parameter/action mismatch approval inside the SAME task is also rejected cleanly
    mismatch_plan_id, _ = _seed_plan(
        [
            {
                "step_id": "step_1",
                "tool_name": "file_writer",
                "parameters": {
                    "path": "artifacts/reports/expected.txt",
                    "content": "expected",
                    "mode": "overwrite",
                },
                "risk_level": RiskLevel.HIGH.value,
                "policy_decision": PolicyDecision.REQUIRE_APPROVAL.value,
                "requires_approval": True,
            }
        ]
    )
    mismatch_run1 = api_client.post(
        "/api/v1/executions",
        json={"plan_id": mismatch_plan_id, "auto_start": True},
    )
    assert mismatch_run1.status_code == 201
    mismatch_app_id = mismatch_run1.json()["steps"][0]["approval_id"]
    mismatch_task_id = mismatch_run1.json()["task_id"]
    assert mismatch_app_id is not None

    # Create another approved approval on the same task pointing at a different target
    db = get_session_factory()()
    try:
        wrong_target_app = approval_service.create_approval_request(
            db,
            ApprovalCreate(
                task_id=mismatch_task_id,
                action_type="file_writer",
                target="artifacts/reports/other-file.txt",
                parameters_snapshot={
                    "path": "artifacts/reports/other-file.txt",
                    "content": "expected",
                    "mode": "overwrite",
                },
            ),
        )
        approval_service.approve_request(db, wrong_target_app.id)
        wrong_target_app_id = str(wrong_target_app.id)
    finally:
        db.close()

    mismatch_resumed = api_client.post(
        f"/api/v1/executions/{mismatch_run1.json()['id']}/resume",
        json={"approval_ids": {"step_1": wrong_target_app_id}},
    )
    assert mismatch_resumed.status_code == 200
    assert mismatch_resumed.json()["status"] == "BLOCKED"
    assert (
        mismatch_resumed.json()["steps"][0]["error_code"]
        == ExecutionErrorCode.APPROVAL_INVALID.value
    )


@pytest.mark.api
def test_execution_security_blocks_arbitrary_tools_protected_paths_and_disabled_tools(
    api_client: TestClient,
) -> None:
    # 1. Raw arbitrary tool payload cannot bypass plan system
    bypass_res = api_client.post(
        "/api/v1/executions",
        json={"tool_name": "file_writer", "parameters": {"path": ".env", "content": "pwned"}},
    )
    assert bypass_res.status_code == 422

    # 2. Unvalidated / blocked plan rejected from creating an execution
    unval_plan_id, _ = _seed_plan(
        [{"step_id": "step_1", "tool_name": "system_info"}],
        status=AIPlanStatus.BLOCKED,
        is_validated=False,
    )
    unval_res = api_client.post("/api/v1/executions", json={"plan_id": unval_plan_id})
    assert unval_res.status_code == 422
    assert unval_res.json()["error"] == ExecutionErrorCode.PLAN_NOT_VALIDATED.value

    # 3. Protected path mutation (credentials.vault / .env / escape) blocked by PolicyEngine even if seeded
    protected_plan_id, _ = _seed_plan(
        [
            {
                "step_id": "step_1",
                "tool_name": "file_writer",
                "parameters": {
                    "path": "credentials.vault",
                    "content": "corrupt",
                    "mode": "overwrite",
                },
            }
        ]
    )
    prot_res = api_client.post("/api/v1/executions", json={"plan_id": protected_plan_id})
    assert prot_res.status_code == 403
    assert prot_res.json()["error"] == ExecutionErrorCode.POLICY_BLOCKED.value

    # 4. Disabling a tool dynamically after plan creation blocks execution at revalidation
    dynamic_plan_id, _ = _seed_plan([{"step_id": "step_1", "tool_name": "resource_monitor"}])
    db = get_session_factory()()
    try:
        api_client.app.state.tool_registry.update_record(  # type: ignore[union-attr]
            db, "resource_monitor", ToolUpdate(enabled=False)
        )
    finally:
        db.close()

    disabled_res = api_client.post("/api/v1/executions", json={"plan_id": dynamic_plan_id})
    assert disabled_res.status_code == 403
    assert disabled_res.json()["error"] == ExecutionErrorCode.TOOL_DISABLED.value


@pytest.mark.api
def test_execution_cancel_from_awaiting_approval_preserves_completed_steps(
    api_client: TestClient,
) -> None:
    plan_id, _ = _seed_plan(
        [
            {"step_id": "step_1", "tool_name": "system_info"},
            {
                "step_id": "step_2",
                "tool_name": "file_manager",
                "parameters": {"action": "delete", "source": "artifacts/reports/nonexistent.txt"},
                "depends_on": ["step_1"],
                "risk_level": RiskLevel.HIGH.value,
                "policy_decision": PolicyDecision.REQUIRE_APPROVAL.value,
                "requires_approval": True,
            },
        ]
    )

    run = api_client.post("/api/v1/executions", json={"plan_id": plan_id})
    assert run.status_code == 201
    exec_id = run.json()["id"]
    assert run.json()["status"] == "AWAITING_APPROVAL"
    assert run.json()["steps"][0]["status"] == "SUCCEEDED"

    cancelled = api_client.post(
        f"/api/v1/executions/{exec_id}/cancel",
        json={"reason": "Aborted by user"},
    )
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["status"] == "CANCELLED"
    assert body["completed_steps"] == 1
    assert body["steps"][0]["status"] == "SUCCEEDED"
    assert body["steps"][1]["status"] == "CANCELLED"
