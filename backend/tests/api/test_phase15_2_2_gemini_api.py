"""Phase 15.2.2 API, credential security, switching, orchestration, and privacy tests for Google Gemini."""

from __future__ import annotations

import json

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_gemini_api_credentials_config_switching_no_fallback_and_privacy(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    key_v1 = "AIzaFirstTestSecretKey11223344"
    key_v2 = "AIzaSecondTestSecretKey55667788"

    ollama_calls = {"count": 0}
    gemini_state: dict[str, object] = {
        "mode": "ok",
        "models": [
            {
                "name": "models/gemini-3-flash-preview",
                "displayName": "Gemini 3 Flash Preview",
                "inputTokenLimit": 1048576,
                "outputTokenLimit": 65536,
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-4-hydrogen",
                "displayName": "Gemini 4 Hydrogen",
                "inputTokenLimit": 1048576,
                "outputTokenLimit": 32768,
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-3.1-pro-preview",
                "displayName": "Gemini 3.1 Pro Preview",
                "supportedGenerationMethods": ["generateContent"],
            },
        ],
    }

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        ollama_calls["count"] += 1
        if request.url.path == "/api/tags":
            return httpx2.Response(
                200,
                json={"models": [{"name": "llama3.2:1b", "size": 1_200_000_000}]},
            )
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.4"})
        if request.url.path == "/api/chat":
            return httpx2.Response(
                200,
                json={
                    "model": "llama3.2:1b",
                    "message": {"role": "assistant", "content": "Ollama reply"},
                    "done": True,
                },
            )
        return httpx2.Response(404)

    def gemini_handler(request: httpx2.Request) -> httpx2.Response:
        mode = gemini_state["mode"]
        sent_key = request.headers.get("x-goog-api-key")
        assert key_v1 not in str(request.url)
        assert key_v2 not in str(request.url)

        if mode == "bad_key_400":
            return httpx2.Response(
                400,
                json={
                    "error": {
                        "status": "INVALID_ARGUMENT",
                        "message": f"API key not valid: {sent_key}",
                        "details": [{"reason": "API_KEY_INVALID"}],
                    }
                },
            )
        if mode == "quota":
            return httpx2.Response(
                429,
                json={
                    "error": {
                        "status": "RESOURCE_EXHAUSTED",
                        "message": f"Free_tier quota exceeded for key {sent_key}",
                    }
                },
            )
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"models": gemini_state["models"]})
        if request.url.path.endswith(":generateContent"):
            body = json.loads(request.content.decode("utf-8"))
            if (body.get("generationConfig") or {}).get("responseMimeType") == "application/json":
                text = '{"provider": "gemini", "ok": true}'
            else:
                text = "Gemini API verified reply"
            return httpx2.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
                    "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 4, "totalTokenCount": 11},
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    factory.set_transport_override("gemini", httpx2.MockTransport(gemini_handler))

    # 1. Honest unconfigured baseline + secret rejection on wrong fields
    initial = api_client.get("/api/v1/ai/providers/gemini")
    assert initial.status_code == 200
    assert initial.json()["connection_status"] == "unconfigured"
    assert initial.json()["has_api_key"] is False
    assert initial.json()["selected_model"] is None

    whitespace_reject = api_client.patch("/api/v1/ai/providers/gemini", json={"api_key": "      "})
    assert whitespace_reject.status_code == 422

    plaintext_cfg_reject = api_client.patch(
        "/api/v1/ai/providers/gemini",
        json={"configuration": {"gemini_api_key": key_v1}},
    )
    assert plaintext_cfg_reject.status_code == 422

    insecure_url_reject = api_client.patch(
        "/api/v1/ai/providers/gemini",
        json={"base_url": "http://generativelanguage.googleapis.com/v1beta"},
    )
    assert insecure_url_reject.status_code == 422

    # 2. Save key v1 + independent Gemini settings while preserving Ollama config
    api_client.patch("/api/v1/ai/providers/ollama", json={"temperature": 0.1, "max_tokens": 256})
    saved_gem = api_client.patch(
        "/api/v1/ai/providers/gemini",
        json={
            "api_key": key_v1,
            "connect_timeout_seconds": 8.0,
            "timeout_seconds": 40.0,
            "temperature": 0.45,
            "max_tokens": 1024,
            "stream_by_default": False,
        },
    )
    assert saved_gem.status_code == 200
    assert saved_gem.json()["has_api_key"] is True
    assert saved_gem.json()["connect_timeout_seconds"] == 8.0
    assert saved_gem.json()["timeout_seconds"] == 40.0
    assert saved_gem.json()["temperature"] == 0.45
    assert saved_gem.json()["max_tokens"] == 1024
    assert saved_gem.json()["stream_by_default"] is False
    assert key_v1 not in saved_gem.text

    # Ollama remained completely independent
    ollama_after = api_client.get("/api/v1/ai/providers/ollama").json()
    assert ollama_after["temperature"] == 0.1
    assert ollama_after["max_tokens"] == 256

    # 3. Invalid key reports 401/error without leaking secret or flipping status to CONNECTED
    gemini_state["mode"] = "bad_key_400"
    bad_conn = api_client.post("/api/v1/ai/providers/gemini/connect").json()
    assert bad_conn["success"] is False
    assert bad_conn["details"]["error_code"] == "AUTHENTICATION_FAILED"
    assert key_v1 not in json.dumps(bad_conn)

    # 4. Replace key cleanly with key v2 -> connect discovers Free Tier models & auto-selects non-stale ID
    gemini_state["mode"] = "ok"
    assert api_client.patch("/api/v1/ai/providers/gemini", json={"api_key": key_v2}).status_code == 200
    ok_conn = api_client.post("/api/v1/ai/providers/gemini/connect")
    assert ok_conn.status_code == 200
    assert ok_conn.json()["success"] is True
    assert ok_conn.json()["available_models_count"] == 2

    status_after = api_client.get("/api/v1/ai/providers/gemini").json()
    assert status_after["connection_status"] == "connected"
    assert status_after["last_connected_at"] is not None
    assert status_after["selected_model"] == "gemini-3-flash-preview"
    assert status_after["selected_model_available"] is True

    # Selecting deprecated model fails cleanly; selecting valid second model succeeds
    dep_attempt = api_client.patch("/api/v1/ai/providers/gemini", json={"selected_model": "gemini-1.5-flash"})
    assert dep_attempt.status_code == 422
    assert dep_attempt.json()["error"] == "MODEL_NOT_AVAILABLE"

    assert api_client.patch("/api/v1/ai/providers/gemini", json={"selected_model": "gemini-4-hydrogen"}).status_code == 200

    # 5. Manual switching preserves conversation history & never silently falls back on error
    assert api_client.post("/api/v1/ai/providers/ollama/connect").json()["success"] is True
    assert api_client.patch("/api/v1/ai/providers/ollama", json={"selected_model": "llama3.2:1b"}).status_code == 200

    convo = api_client.post("/api/v1/conversations", json={"title": "Provider Switch Test"}).json()
    conv_id = convo["id"]

    # Switch manually to Gemini and run JSON inference
    assert api_client.put("/api/v1/ai/configuration", json={"selected_provider_id": "gemini"}).status_code == 200
    gen_json = api_client.post(
        "/api/v1/ai/generate",
        json={"prompt": "Return JSON", "response_format": "json"},
    )
    assert gen_json.status_code == 200
    assert gen_json.json()["provider_id"] == "gemini"
    assert gen_json.json()["structured_output"] == {"provider": "gemini", "ok": True}

    # Switch manually to Ollama cleanly without losing conversation record
    assert api_client.put("/api/v1/ai/configuration", json={"selected_provider_id": "ollama"}).status_code == 200
    cfg_check = api_client.get("/api/v1/ai/configuration").json()
    assert cfg_check["selected_provider_id"] == "ollama"
    assert api_client.get(f"/api/v1/conversations/{conv_id}").status_code == 200

    # Switch back to Gemini and exhaust quota -> must fail closed and make ZERO silent Ollama calls
    assert api_client.put("/api/v1/ai/configuration", json={"selected_provider_id": "gemini"}).status_code == 200
    ollama_before = ollama_calls["count"]
    gemini_state["mode"] = "quota"
    quota_err = api_client.post("/api/v1/ai/generate", json={"prompt": "Should fail closed"})
    assert quota_err.status_code == 429
    assert quota_err.json()["error"] == "FREE_QUOTA_EXHAUSTED"
    assert key_v2 not in quota_err.text
    assert ollama_calls["count"] == ollama_before

    # Disconnect deletes DPAPI key cleanly & logs/credentials never expose raw API keys
    disc = api_client.post("/api/v1/ai/providers/gemini/disconnect")
    assert disc.status_code == 200
    assert disc.json()["has_api_key"] is False
    assert disc.json()["connection_status"] == "unconfigured"

    logs_text = api_client.get("/api/v1/logs?limit=100&offset=0").text
    assert key_v1 not in logs_text
    assert key_v2 not in logs_text


@pytest.mark.api
def test_gemini_orchestrator_conversation_history_and_security_boundaries(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    gem_key = "AIzaOrchBoundaryTestKey001122"
    scenario = {"mode": "system_info"}

    def gemini_orch_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-3-flash-preview",
                            "displayName": "Gemini 3 Flash Preview",
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ]
                },
            )
        if request.url.path.endswith(":generateContent"):
            body = json.loads(request.content.decode("utf-8"))
            sys_txt = str((body.get("systemInstruction") or {}).get("parts", [{}])[0].get("text", "")).lower()
            if "intent" in sys_txt or "classify" in sys_txt:
                reply = json.dumps(
                    {
                        "intent": "SYSTEM_INFORMATION",
                        "confidence": 0.95,
                        "entities": {},
                        "required_parameters": [],
                        "missing_parameters": [],
                        "requires_clarification": False,
                        "clarification_question": None,
                        "reasoning": "Inspect local host telemetry.",
                    }
                )
            elif scenario["mode"] == "unregistered_tool":
                reply = json.dumps(
                    {
                        "summary": "Unauthorized shell",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "HIGH",
                        "user_explanation": "Attempting direct shell",
                        "steps": [
                            {
                                "step_id": "step_1",
                                "tool_name": "run_arbitrary_shell",
                                "description": "Bypass registry",
                                "parameters": {"cmd": "whoami"},
                                "depends_on": [],
                            }
                        ],
                    }
                )
            elif scenario["mode"] == "malformed":
                reply = "{invalid-json"
            else:
                reply = json.dumps(
                    {
                        "summary": "Collect local system telemetry",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "LOW",
                        "user_explanation": "I can safely gather local system info once approved.",
                        "steps": [
                            {
                                "step_id": "step_1",
                                "tool_name": "system_info",
                                "description": "Inspect CPU/RAM/OS state",
                                "parameters": {},
                                "depends_on": [],
                            }
                        ],
                    }
                )
            return httpx2.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": reply}]}, "finishReason": "STOP"}]},
            )
        return httpx2.Response(404)

    factory.set_transport_override("gemini", httpx2.MockTransport(gemini_orch_handler))
    assert api_client.patch("/api/v1/ai/providers/gemini", json={"api_key": gem_key}).status_code == 200
    assert api_client.post("/api/v1/ai/providers/gemini/connect").json()["success"] is True
    assert api_client.put("/api/v1/ai/configuration", json={"selected_provider_id": "gemini"}).status_code == 200

    chat_res = api_client.post("/api/v1/ai/chat", json={"message": "Show me system status"})
    assert chat_res.status_code == 200
    conv_id = chat_res.json()["conversation_id"]
    plan = chat_res.json()["plan"]
    assert plan["status"] == "validated"
    assert plan["steps"][0]["tool_name"] == "system_info"

    # Follow-up continue retains conversation messages
    cont_res = api_client.post(
        f"/api/v1/ai/conversations/{conv_id}/continue",
        json={"message": "Check again"},
    )
    assert cont_res.status_code == 200
    msgs = api_client.get(f"/api/v1/conversations/{conv_id}/messages").json()["items"]
    assert len(msgs) >= 4

    # Hallucinated/unregistered tool rejected strictly by PlanValidator
    scenario["mode"] = "unregistered_tool"
    blocked = api_client.post("/api/v1/ai/plan", json={"message": "Run powershell"})
    assert blocked.status_code == 422
    assert blocked.json()["error"] in {"UNKNOWN_TOOL", "PLAN_VALIDATION_FAILED"}

    # Malformed LLM output fails cleanly
    scenario["mode"] = "malformed"
    malformed = api_client.post("/api/v1/ai/plan", json={"message": "Inspect system"})
    assert malformed.status_code == 422
    assert malformed.json()["error"] == "PLAN_GENERATION_FAILED"
