"""End-to-end API, security, orchestration, execution, and WebSocket tests for Phase 11."""

import json
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core.constants import MessageRole
from app.database.session import session_scope
from app.schemas.conversation import MessageCreate
from app.services import conversation_service


@pytest.mark.api
def test_memory_api_lifecycle_settings_extraction_security_and_ws_events(
    api_client: TestClient,
) -> None:
    with api_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["event_type"] == "connected"

        # 1. Create approved preference + project memories
        pref = api_client.post(
            "/api/v1/memory",
            json={
                "category": "user_preferences",
                "title": "Summary Style",
                "content": "Always provide concise step summaries before applying changes.",
                "importance_score": 0.85,
                "is_important": True,
                "is_user_approved": True,
            },
        )
        assert pref.status_code == 201, pref.text
        pref_id = pref.json()["id"]

        proj = api_client.post(
            "/api/v1/memory",
            json={
                "category": "project_memory",
                "title": "Main Repository Workspace",
                "content": "Primary Python FastAPI and Electron repo is D:\\personal-automation-bot",
                "importance_score": 0.8,
                "is_user_approved": True,
            },
        )
        assert proj.status_code == 201, proj.text
        proj_id = proj.json()["id"]

        # 2. Sensitive content blocked cleanly (422 SENSITIVE_CONTENT_BLOCKED)
        bad_secret = api_client.post(
            "/api/v1/memory",
            json={
                "category": "user_preferences",
                "title": "Secret Leak",
                "content": "Use token github_pat_1234567890abcdefghijklmno",
                "is_user_approved": True,
            },
        )
        assert bad_secret.status_code == 422
        assert bad_secret.json()["error"] == "SENSITIVE_CONTENT_BLOCKED"

        # 3. Temporary memory creation & clear requires explicit ?confirm=true
        temp = api_client.post(
            "/api/v1/memory",
            json={
                "category": "temporary_context",
                "title": "Current Scratch File",
                "content": "Currently reviewing docs/ROADMAP.md for release checklist.",
                "ttl_seconds": 600,
            },
        )
        assert temp.status_code == 201
        temp_id = temp.json()["id"]

        unconfirmed_temp_clear = api_client.delete("/api/v1/memory/temporary")
        assert unconfirmed_temp_clear.status_code == 403
        assert unconfirmed_temp_clear.json()["error"] == "MEMORY_APPROVAL_REQUIRED"

        # 4. Search & detail access logging (non-content logs)
        search_res = api_client.get("/api/v1/memory/search", params={"q": "FastAPI Electron"})
        assert search_res.status_code == 200
        assert search_res.json()["total"] == 1
        assert search_res.json()["items"][0]["memory"]["id"] == proj_id

        detail_res = api_client.get(f"/api/v1/memory/{proj_id}")
        assert detail_res.status_code == 200
        assert len(detail_res.json()["recent_access_logs"]) >= 1

        # 5. Archive -> hidden from search -> Restore -> Delete permanently -> never reappears
        assert api_client.post(f"/api/v1/memory/{proj_id}/archive").status_code == 200
        assert (
            api_client.get("/api/v1/memory/search", params={"q": "FastAPI Electron"}).json()["total"]
            == 0
        )
        assert api_client.post(f"/api/v1/memory/{proj_id}/restore").status_code == 200
        assert api_client.delete(f"/api/v1/memory/{proj_id}").status_code == 200
        assert api_client.get(f"/api/v1/memory/{proj_id}").status_code == 404
        assert (
            api_client.get("/api/v1/memory/search", params={"q": "FastAPI Electron"}).json()["total"]
            == 0
        )

        # 6. Categories expose separated read-only system_knowledge
        cats = api_client.get("/api/v1/memory/categories")
        assert cats.status_code == 200
        assert cats.json()["system_knowledge"]["isolated_from_personal_memory"] is True
        assert cats.json()["system_knowledge"]["total_registered_tools"] >= 69

        # 7. Controlled extraction from conversation holds persistent fact pending approval
        conv_res = api_client.post(
            "/api/v1/conversations",
            json={"title": "Onboarding chat"},
        ).json()
        with session_scope() as db_sess:
            conversation_service.add_message(
                db_sess,
                UUID(conv_res["id"]),
                MessageCreate(
                    role=MessageRole.USER,
                    content="My React frontend project codebase uses Vite and plain CSS.",
                ),
            )
        extracted = api_client.post(
            "/api/v1/memory/extract",
            json={"conversation_id": conv_res["id"]},
        )
        assert extracted.status_code == 200
        assert extracted.json()["extracted_count"] == 1
        assert extracted.json()["candidates"][0]["status"] == "stored_pending_approval"

        # 8. Memory settings respect AppSetting store & clear temporary works with confirm=true
        put_cfg = api_client.put(
            "/api/v1/memory/settings",
            json={"temporary_ttl_seconds": 1800, "auto_extract_enabled": True},
        )
        assert put_cfg.status_code == 200
        assert put_cfg.json()["temporary_ttl_seconds"] == 1800
        setting_row = api_client.get("/api/v1/settings/memory.temporary_ttl_seconds")
        assert setting_row.status_code == 200
        assert setting_row.json()["value"] == "1800"

        cleared_temp = api_client.delete("/api/v1/memory/temporary?confirm=true")
        assert cleared_temp.status_code == 200
        assert cleared_temp.json()["deleted_count"] == 1
        assert api_client.get(f"/api/v1/memory/{temp_id}").status_code == 404

        # 9. Verify WebSocket events occurred WITHOUT leaking plaintext memory text
        ws_frames = [ws.receive_json() for _ in range(8)]
        event_names = {f["event_type"] for f in ws_frames}
        assert "memory.created" in event_names
        assert "memory.archived" in event_names
        assert "memory.deleted" in event_names
        serialized_ws = json.dumps(ws_frames)
        assert "Main Repository Workspace" not in serialized_ws
        assert "Always provide concise step summaries" not in serialized_ws
        assert pref_id


@pytest.mark.api
def test_workflow_intelligence_end_to_end_ai_context_and_engine_approvals(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]

    # Store an approved project memory + an UNAPPROVED memory to prove isolation in Ollama context
    api_client.post(
        "/api/v1/memory",
        json={
            "category": "project_memory",
            "title": "Usual Dev Check",
            "content": "Standard development environment health check uses system_info and resource_monitor.",
            "is_important": True,
            "is_user_approved": True,
        },
    )
    api_client.post(
        "/api/v1/memory",
        json={
            "category": "personal_context",
            "title": "Secret Unapproved Habit",
            "content": "UNAPPROVED_MARKER_DO_NOT_LEAK into prompt context.",
            "is_user_approved": False,
        },
    )

    seen_user_prompts: list[str] = []
    # Queue:
    # Run 1 (chat + plan): system_info -> resource_monitor
    # Run 2 (chat + plan): system_info -> resource_monitor (triggers pattern detection via terminal hook!)
    # Run 3 (understand): verifies memory & workflow context delivered cleanly to Ollama
    plan_steps = [
        {
            "step_id": "step_1",
            "tool_name": "system_info",
            "description": "Collect OS info",
            "parameters": {},
            "depends_on": [],
        },
        {
            "step_id": "step_2",
            "tool_name": "resource_monitor",
            "description": "Collect CPU/memory telemetry",
            "parameters": {},
            "depends_on": ["step_1"],
        },
    ]
    canned = iter(
        [
            {
                "intent": "SYSTEM_INFORMATION",
                "confidence": 0.94,
                "entities": {},
                "required_parameters": [],
                "missing_parameters": [],
                "requires_clarification": False,
                "clarification_question": None,
                "reasoning": "Read host info and metrics.",
            },
            {
                "summary": "Check usual dev environment telemetry",
                "requires_clarification": False,
                "clarification_question": None,
                "collected_parameters": {},
                "missing_parameters": [],
                "estimated_complexity": "LOW",
                "user_explanation": "Inspect system info and resources.",
                "steps": plan_steps,
            },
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
                "summary": "Check usual dev environment telemetry",
                "requires_clarification": False,
                "clarification_question": None,
                "collected_parameters": {},
                "missing_parameters": [],
                "estimated_complexity": "LOW",
                "user_explanation": "Inspect system info and resources.",
                "steps": plan_steps,
            },
            {
                "intent": "SYSTEM_INFORMATION",
                "confidence": 0.95,
                "entities": {},
                "required_parameters": [],
                "missing_parameters": [],
                "requires_clarification": False,
                "clarification_question": None,
                "reasoning": "Uses memory context safely.",
            },
        ]
    )

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            for msg in body.get("messages", []):
                if msg.get("role") == "user":
                    seen_user_prompts.append(str(msg.get("content", "")))
            return httpx2.Response(
                200,
                json={
                    "model": "llama3.2:1b",
                    "message": {"role": "assistant", "content": json.dumps(next(canned))},
                    "done": True,
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    assert (
        api_client.put(
            "/api/v1/ai/configuration",
            json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
        ).status_code
        == 200
    )

    # Execute plan twice cleanly through AutomationEngine -> terminal hook automatically analyzes!
    exec_ids: list[str] = []
    for _ in range(2):
        plan = api_client.post(
            "/api/v1/ai/plan",
            json={"message": "Check my usual dev environment telemetry"},
        )
        assert plan.status_code == 200, plan.text
        plan_id = plan.json()["id"]
        run = api_client.post(
            "/api/v1/executions",
            json={"plan_id": plan_id, "auto_start": True},
        )
        assert run.status_code == 201, run.text
        assert run.json()["status"] == "COMPLETED"
        exec_ids.append(run.json()["id"])

    # 1. Verify Ollama prompt received bounded approved memory and excluded unapproved memory
    assert seen_user_prompts
    assert "Usual Dev Check" in seen_user_prompts[0]
    assert "UNAPPROVED_MARKER_DO_NOT_LEAK" not in seen_user_prompts[0]

    # 2. Verify Workflow Intelligence overview detected 1 pattern + created recommendation automatically
    ov = api_client.get("/api/v1/workflow-intelligence/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["analytics"]["total_patterns_detected"] == 1
    assert len(ov_data["patterns"]) == 1
    assert ov_data["patterns"][0]["execution_count"] == 2
    assert len(ov_data["recommendations"]) >= 1
    rec_id = ov_data["recommendations"][0]["id"]

    # 3. Accept recommendation -> creates Workflow WITHOUT auto-executing a 3rd time!
    accepted = api_client.post(
        f"/api/v1/workflow-intelligence/recommendations/{rec_id}/accept",
        json={"workflow_name": "Usual Dev Telemetry"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"
    wf_id = accepted.json()["workflow_id"]
    assert wf_id is not None
    assert api_client.get("/api/v1/executions").json()["total"] == 2

    # 4. Run reusable workflow ONLY when explicitly requested, pausing then resuming -> COMPLETED
    paused = api_client.patch(
        f"/api/v1/workflow-intelligence/workflows/{wf_id}",
        json={"enabled": False},
    )
    assert paused.status_code == 200
    assert paused.json()["enabled"] is False
    denied_paused = api_client.post(
        f"/api/v1/workflow-intelligence/workflows/{wf_id}/run",
    )
    assert denied_paused.status_code == 403
    assert denied_paused.json()["error"] == "WORKFLOW_POLICY_DENIED"

    assert (
        api_client.patch(
            f"/api/v1/workflow-intelligence/workflows/{wf_id}",
            json={"enabled": True},
        ).status_code
        == 200
    )
    run_wf = api_client.post(f"/api/v1/workflow-intelligence/workflows/{wf_id}/run")
    assert run_wf.status_code == 200
    assert run_wf.json()["status"] == "COMPLETED"
    assert UUID(run_wf.json()["execution_id"])

    # 5. Reusable workflow containing a HIGH-risk step MUST enforce AutomationEngine approval gates!
    high_risk_wf = api_client.post(
        "/api/v1/workflow-intelligence/workflows",
        json={
            "name": "Overwrite Report Workflow",
            "description": "Tests AutomationEngine approval enforcement",
            "steps": [
                {
                    "step_id": "step_1",
                    "tool_name": "file_writer",
                    "description": "Overwrite workspace note",
                    "parameters": {
                        "path": "artifacts/reports/wf_check.txt",
                        "content": "hello",
                        "mode": "overwrite",
                    },
                    "depends_on": [],
                }
            ],
        },
    )
    assert high_risk_wf.status_code == 201, high_risk_wf.text
    high_wf_id = high_risk_wf.json()["id"]
    gated_run = api_client.post(f"/api/v1/workflow-intelligence/workflows/{high_wf_id}/run")
    assert gated_run.status_code == 200
    assert gated_run.json()["status"] == "AWAITING_APPROVAL"
    assert gated_run.json()["requires_approval"] is True

    # 6. Feedback & follow-up understand prompt includes <workflow_context_data> cleanly
    fb = api_client.post(
        "/api/v1/workflow-intelligence/feedback",
        json={
            "execution_id": exec_ids[1],
            "user_rating": "successful",
            "feedback_text": "Works reliably every launch.",
        },
    )
    assert fb.status_code == 201

    understand = api_client.post(
        "/api/v1/ai/understand",
        json={"message": "Check Usual Dev Telemetry"},
    )
    assert understand.status_code == 200
    assert "Usual Dev Telemetry" in seen_user_prompts[-1]

    # 7. Delete unreferenced reusable workflow cleanly while keeping execution history intact
    del_wf = api_client.delete(f"/api/v1/workflow-intelligence/workflows/{high_wf_id}")
    assert del_wf.status_code == 200
    assert del_wf.json()["deleted"] is True
    assert api_client.get(f"/api/v1/executions/{gated_run.json()['execution_id']}").status_code == 200
