"""API tests for Phase 5 orchestration endpoints, clarifications, validation, providers, and WebSocket events."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_orchestration_clarification_continue_validate_cancel_and_ws_events(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]

    # Scenario queue across turns:
    # Turn 1 (chat ambiguous): "Delete the old files." -> intent asks for directory -> persisted plan in CLARIFICATION_REQUIRED
    # Turn 2 (continue conversation): "artifacts/reports/old.txt" -> FILE_OPERATION -> plan with file_manager:delete -> HIGH risk AWAITING_APPROVAL
    responses = iter(
        [
            {
                "intent": "FILE_OPERATION",
                "confidence": 0.88,
                "entities": {"action": "delete"},
                "required_parameters": ["directory_or_file"],
                "missing_parameters": ["source"],
                "requires_clarification": True,
                "clarification_question": "Which directory or file path should be deleted?",
                "reasoning": "Missing target file path.",
            },
            {
                "intent": "FILE_OPERATION",
                "confidence": 0.95,
                "entities": {"action": "delete", "source": "artifacts/reports/old.txt"},
                "required_parameters": ["action", "source"],
                "missing_parameters": [],
                "requires_clarification": False,
                "clarification_question": None,
                "reasoning": "User supplied exact file path.",
            },
            {
                "summary": "Delete specified report file",
                "requires_clarification": False,
                "clarification_question": None,
                "collected_parameters": {"action": "delete", "source": "artifacts/reports/old.txt"},
                "missing_parameters": [],
                "estimated_complexity": "HIGH",
                "user_explanation": "Remove artifacts/reports/old.txt once user approves.",
                "steps": [
                    {
                        "step_id": "step_1",
                        "tool_name": "file_manager",
                        "description": "Delete artifacts/reports/old.txt",
                        "parameters": {"action": "delete", "source": "artifacts/reports/old.txt"},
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

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    cfg_resp = api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
    )
    assert cfg_resp.status_code == 200

    with api_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["event_type"] == "connected"

        # 1. Ambiguous instruction requests clarification and preserves collected state
        turn1 = api_client.post(
            "/api/v1/ai/chat",
            json={"message": "Delete the old files."},
        )
        assert turn1.status_code == 200
        body1 = turn1.json()
        assert body1["classification"]["requires_clarification"] is True
        assert body1["plan"]["status"] == "clarification_required"
        assert "Which directory or file path" in body1["assistant_message"]
        conv_id = body1["conversation_id"]

        seen_events_t1 = {ws.receive_json()["event_type"] for _ in range(4)}
        assert "ai.intent_detected" in seen_events_t1
        assert "ai.clarification_required" in seen_events_t1

        # 2. Continue conversation with answer -> generates HIGH-risk plan (AWAITING_APPROVAL calculated server-side)
        turn2 = api_client.post(
            f"/api/v1/ai/conversations/{conv_id}/continue",
            json={"message": "Use artifacts/reports/old.txt"},
        )
        assert turn2.status_code == 200
        body2 = turn2.json()
        plan = body2["plan"]
        assert plan["status"] == "awaiting_approval"
        assert plan["is_validated"] is True
        assert plan["steps"][0]["risk_level"] == "high"
        assert plan["steps"][0]["policy_decision"] == "require_approval"
        assert plan["steps"][0]["requires_approval"] is True
        plan_id = plan["id"]

        seen_events_t2 = {ws.receive_json()["event_type"] for _ in range(7)}
        assert "ai.provider_request_started" in seen_events_t2
        assert "ai.provider_request_completed" in seen_events_t2
        assert "ai.plan_generated" in seen_events_t2
        assert "ai.plan_validation_completed" in seen_events_t2

    # 3. Inspect plan via GET and verify list
    get_resp = api_client.get(f"/api/v1/ai/plans/{plan_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == plan_id

    list_resp = api_client.get(f"/api/v1/ai/plans?conversation_id={conv_id}")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 2

    # 4. Disabling file_manager causes re-validation to mark the plan VALIDATION_FAILED
    disable_resp = api_client.patch("/api/v1/tools/file_manager", json={"enabled": False})
    assert disable_resp.status_code == 200

    reval_resp = api_client.post(f"/api/v1/ai/plans/{plan_id}/validate")
    assert reval_resp.status_code == 200
    assert reval_resp.json()["is_valid"] is False
    assert reval_resp.json()["status"] == "validation_failed"
    assert "disabled" in reval_resp.json()["errors"][0].lower()

    # Re-enable and re-validate -> back to awaiting_approval
    api_client.patch("/api/v1/tools/file_manager", json={"enabled": True})
    reval_ok = api_client.post(f"/api/v1/ai/plans/{plan_id}/validate")
    assert reval_ok.status_code == 200
    assert reval_ok.json()["is_valid"] is True
    assert reval_ok.json()["status"] == "awaiting_approval"

    # 5. Cancel plan
    cancel_resp = api_client.post(f"/api/v1/ai/plans/{plan_id}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"
    assert cancel_resp.json()["is_validated"] is False


@pytest.mark.api
def test_orchestration_with_gemini_quota_exhaustion_and_no_paid_fallback(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    secret_key = "AIzaOrchSecretTestKey99887766"

    def gemini_handler(request: httpx2.Request) -> httpx2.Response:
        if "models" in request.url.path and request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}]},
            )
        if request.url.path.endswith(":generateContent"):
            body_txt = request.content.decode("utf-8")
            if "TriggerQuota" in body_txt:
                return httpx2.Response(
                    429,
                    json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Exceeded free_tier quota"}},
                )
            if "Intent Classifier" in body_txt:
                obj = {
                    "intent": "SYSTEM_INFORMATION",
                    "confidence": 0.9,
                    "entities": {},
                    "required_parameters": [],
                    "missing_parameters": [],
                    "requires_clarification": False,
                    "clarification_question": None,
                    "reasoning": "Host diagnostics request",
                }
            else:
                obj = {
                    "summary": "Collect host information",
                    "requires_clarification": False,
                    "clarification_question": None,
                    "collected_parameters": {},
                    "missing_parameters": [],
                    "estimated_complexity": "LOW",
                    "user_explanation": "Read host system details.",
                    "steps": [
                        {
                            "step_id": "step_1",
                            "tool_name": "system_info",
                            "description": "Collect OS info",
                            "parameters": {},
                            "depends_on": [],
                        }
                    ],
                }
            return httpx2.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}, "finishReason": "STOP"}]},
            )
        return httpx2.Response(404)

    factory.set_transport_override("gemini", httpx2.MockTransport(gemini_handler))

    # Configure Gemini free tier via Phase 4 API and select it
    api_client.patch(
        "/api/v1/ai/providers/gemini",
        json={"api_key": secret_key, "selected_model": "gemini-2.5-flash"},
    )
    api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "gemini", "selected_model_id": "gemini-2.5-flash"},
    )

    plan_resp = api_client.post(
        "/api/v1/ai/plan",
        json={"message": "Inspect host OS version"},
    )
    assert plan_resp.status_code == 200
    assert plan_resp.json()["provider_id"] == "gemini"
    assert plan_resp.json()["status"] == "validated"
    assert secret_key not in plan_resp.text

    # Free quota exhausted -> 429 PROVIDER_QUOTA_EXHAUSTED, no silent paid or Ollama fallback
    quota_resp = api_client.post(
        "/api/v1/ai/plan",
        json={"message": "TriggerQuota fail test"},
    )
    assert quota_resp.status_code == 429
    assert quota_resp.json()["error"] == "PROVIDER_QUOTA_EXHAUSTED"
    assert secret_key not in quota_resp.text


@pytest.mark.api
def test_orchestration_invalid_json_provider_unavailable_and_unsupported_intent(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
    )

    # 1. Invalid JSON from AI provider -> 422 INTENT_CLASSIFICATION_FAILED
    def invalid_json_handler(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={"model": "llama3.2:1b", "message": {"role": "assistant", "content": "Not valid JSON"}, "done": True},
        )

    factory.set_transport_override("ollama", httpx2.MockTransport(invalid_json_handler))
    bad_intent = api_client.post("/api/v1/ai/understand", json={"message": "Do something"})
    assert bad_intent.status_code == 422
    assert bad_intent.json()["error"] == "INTENT_CLASSIFICATION_FAILED"

    # 2. Unsupported future-phase intent -> 422 UNSUPPORTED_INTENT on /plan, safe message on /chat
    def reminder_intent_handler(_: httpx2.Request) -> httpx2.Response:
        obj = {
            "intent": "REMINDER_TASK",
            "confidence": 0.91,
            "entities": {"reminder": "Standup"},
            "required_parameters": [],
            "missing_parameters": [],
            "requires_clarification": False,
            "clarification_question": None,
            "reasoning": "Recurring reminder task requested.",
        }
        return httpx2.Response(
            200,
            json={"model": "llama3.2:1b", "message": {"role": "assistant", "content": json.dumps(obj)}, "done": True},
        )

    factory.set_transport_override("ollama", httpx2.MockTransport(reminder_intent_handler))
    unsup_plan = api_client.post("/api/v1/ai/plan", json={"message": "Set a daily standup reminder"})
    assert unsup_plan.status_code == 422
    assert unsup_plan.json()["error"] == "UNSUPPORTED_INTENT"

    # 3. Unreachable Ollama -> 503 PROVIDER_UNAVAILABLE
    def connect_fail(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused")

    factory.set_transport_override("ollama", httpx2.MockTransport(connect_fail))
    down_resp = api_client.post("/api/v1/ai/understand", json={"message": "Show files"})
    assert down_resp.status_code == 503
    assert down_resp.json()["error"] == "PROVIDER_UNAVAILABLE"
