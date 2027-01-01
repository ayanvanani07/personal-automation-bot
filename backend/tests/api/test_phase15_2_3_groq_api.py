"""Phase 15.2.3 API, cooldown recovery, orchestration, switching, and security tests for Groq."""

from __future__ import annotations

import json

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_groq_api_config_cooldown_recovery_no_fallback_and_switching(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    key_v1 = "gsk_FirstPhase1523Secret11223344"
    key_v2 = "gsk_SecondPhase1523Secret55667788"

    ollama_calls = {"count": 0}
    gemini_calls = {"count": 0}
    groq_state = {"mode": "ok"}

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        ollama_calls["count"] += 1
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": [{"name": "llama3.2:1b", "size": 1_200_000_000}]})
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.4"})
        return httpx2.Response(404)

    def gemini_handler(request: httpx2.Request) -> httpx2.Response:
        gemini_calls["count"] += 1
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"models": [{"name": "models/gemini-3-flash-preview", "supportedGenerationMethods": ["generateContent"]}]},
            )
        return httpx2.Response(404)

    def groq_handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers.get("authorization") in {f"Bearer {key_v1}", f"Bearer {key_v2}"}

        if groq_state["mode"] == "bad_key":
            return httpx2.Response(401, json={"error": {"message": f"Invalid API key {key_v1}"}})
        if groq_state["mode"] == "tpm_cooldown":
            return httpx2.Response(
                429,
                headers={
                    "retry-after": "25",
                    "x-ratelimit-limit-tokens": "8000",
                    "x-ratelimit-remaining-tokens": "0",
                    "x-ratelimit-reset-tokens": "25s",
                },
                json={"error": {"message": "Rate limit reached on tokens per minute (TPM). Please try again in 25s."}},
            )
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                headers={
                    "x-ratelimit-limit-requests": "100",
                    "x-ratelimit-remaining-requests": "99",
                    "x-ratelimit-limit-tokens": "8000",
                    "x-ratelimit-remaining-tokens": "8000",
                },
                json={
                    "data": [
                        {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072, "max_completion_tokens": 65536, "active": True},
                        {"id": "qwen/qwen3.8-27b", "owned_by": "Alibaba Cloud", "context_window": 131072, "max_completion_tokens": 16384, "active": True},
                        {"id": "meta-llama/llama-prompt-guard-2-22m", "owned_by": "Meta", "context_window": 512, "active": True},
                    ]
                },
            )
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            text = '{"groq": true}' if (body.get("response_format") or {}).get("type") == "json_object" else "Groq OK"
            return httpx2.Response(
                200,
                headers={
                    "x-ratelimit-limit-requests": "100",
                    "x-ratelimit-remaining-requests": "98",
                    "x-ratelimit-limit-tokens": "8000",
                    "x-ratelimit-remaining-tokens": "7920",
                    "x-ratelimit-reset-tokens": "500ms",
                },
                json={
                    "model": str(body["model"]),
                    "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    factory.set_transport_override("gemini", httpx2.MockTransport(gemini_handler))
    factory.set_transport_override("groq", httpx2.MockTransport(groq_handler))

    # 1. Honest baseline & secret rejection
    initial = api_client.get("/api/v1/ai/providers/groq").json()
    assert initial["connection_status"] == "unconfigured"
    assert initial["has_api_key"] is False
    assert api_client.patch("/api/v1/ai/providers/groq", json={"api_key": "   "}).status_code == 422
    assert api_client.patch("/api/v1/ai/providers/groq", json={"base_url": "http://api.groq.com/openai/v1"}).status_code == 422

    # 2. Save key + independent Groq runtime config
    api_client.patch("/api/v1/ai/providers/ollama", json={"temperature": 0.15})
    saved = api_client.patch(
        "/api/v1/ai/providers/groq",
        json={
            "api_key": key_v1,
            "connect_timeout_seconds": 6.0,
            "timeout_seconds": 35.0,
            "temperature": 0.4,
            "max_tokens": 768,
            "stream_by_default": False,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["has_api_key"] is True
    assert saved.json()["connect_timeout_seconds"] == 6.0
    assert saved.json()["timeout_seconds"] == 35.0
    assert saved.json()["temperature"] == 0.4
    assert saved.json()["max_tokens"] == 768
    assert key_v1 not in saved.text
    assert api_client.get("/api/v1/ai/providers/ollama").json()["temperature"] == 0.15

    # Invalid key test fails honestly
    groq_state["mode"] = "bad_key"
    bad_conn = api_client.post("/api/v1/ai/providers/groq/connect").json()
    assert bad_conn["success"] is False
    assert bad_conn["details"]["error_code"] == "AUTHENTICATION_FAILED"
    assert key_v1 not in json.dumps(bad_conn)

    # 3. Replace key cleanly & connect -> discovers live chat models cleanly
    groq_state["mode"] = "ok"
    assert api_client.patch("/api/v1/ai/providers/groq", json={"api_key": key_v2}).status_code == 200
    ok_conn = api_client.post("/api/v1/ai/providers/groq/connect").json()
    assert ok_conn["success"] is True
    assert ok_conn["available_models_count"] == 2  # prompt-guard filtered

    status_ok = api_client.get("/api/v1/ai/providers/groq").json()
    assert status_ok["connection_status"] == "connected"
    assert status_ok["selected_model"] == "openai/gpt-oss-20b"
    assert status_ok["selected_model_available"] is True
    assert status_ok["rate_limit_state"] == "ok"

    # Reject guardrail utility selection cleanly
    assert api_client.patch("/api/v1/ai/providers/groq", json={"selected_model": "meta-llama/llama-prompt-guard-2-22m"}).status_code == 422

    # 4. Switch to Groq, trigger 429 TPM -> cooldown persisted cleanly & NO silent fallback occurs
    assert api_client.put("/api/v1/ai/configuration", json={"selected_provider_id": "groq"}).status_code == 200
    ollama_before = ollama_calls["count"]
    gemini_before = gemini_calls["count"]
    groq_state["mode"] = "tpm_cooldown"

    rl_res = api_client.post("/api/v1/ai/generate", json={"prompt": "Hit TPM limit"})
    assert rl_res.status_code == 429
    assert rl_res.json()["error"] == "RATE_LIMIT_EXCEEDED"
    assert ollama_calls["count"] == ollama_before
    assert gemini_calls["count"] == gemini_before

    after_rl = api_client.get("/api/v1/ai/providers/groq").json()
    assert after_rl["connection_status"] == "error"
    assert after_rl["is_available"] is False
    assert after_rl["last_connected_at"] is not None
    assert after_rl["rate_limit_state"] == "cooldown"
    assert after_rl["rate_limit_kind"] == "tpm"
    assert after_rl["cooldown_until"] is not None
    assert after_rl["retry_after_seconds"] and after_rl["retry_after_seconds"] > 0

    # Recovery clears cooldown cleanly
    groq_state["mode"] = "ok"
    rec = api_client.post("/api/v1/ai/providers/groq/generate", json={"prompt": "Recovered"}) if False else api_client.post("/api/v1/ai/generate", json={"prompt": "Recovered", "response_format": "json"})
    assert rec.status_code == 200
    assert rec.json()["structured_output"] == {"groq": True}
    recovered = api_client.get("/api/v1/ai/providers/groq").json()
    assert recovered["connection_status"] == "connected"
    assert recovered["rate_limit_state"] == "ok"
    assert recovered["cooldown_until"] is None

    # 5. Provider switching preserves conversation & disconnect removes DPAPI credential
    conv_id = api_client.post("/api/v1/conversations", json={"title": "Groq Switch Conv"}).json()["id"]
    assert api_client.put("/api/v1/ai/configuration", json={"selected_provider_id": "ollama"}).status_code == 200
    assert api_client.get(f"/api/v1/conversations/{conv_id}").status_code == 200

    disc = api_client.post("/api/v1/ai/providers/groq/disconnect")
    assert disc.status_code == 200
    assert disc.json()["has_api_key"] is False
    assert disc.json()["connection_status"] == "unconfigured"

    logs_text = api_client.get("/api/v1/logs?limit=100&offset=0").text
    assert key_v1 not in logs_text
    assert key_v2 not in logs_text


@pytest.mark.api
def test_groq_orchestrator_plan_validation_and_rate_limit_cooldown_in_routing(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    groq_secret = "gsk_Phase1523OrchTestKey001122"
    scenario = {"mode": "valid"}

    def groq_orch(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"data": [{"id": "openai/gpt-oss-20b", "context_window": 131072, "active": True}]})
        if request.url.path.endswith("/chat/completions"):
            if scenario["mode"] == "rate_limit":
                return httpx2.Response(
                    429,
                    headers={"retry-after": "20", "x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "0"},
                    json={"error": {"message": "Rate limit reached on tokens per minute (TPM). Try again in 20s."}},
                )
            body = json.loads(request.content.decode("utf-8"))
            sys_txt = json.dumps(body["messages"])
            if "Intent Classifier" in sys_txt:
                reply = json.dumps(
                    {
                        "intent": "SYSTEM_INFORMATION",
                        "confidence": 0.95,
                        "entities": {},
                        "required_parameters": [],
                        "missing_parameters": [],
                        "requires_clarification": False,
                        "clarification_question": None,
                        "reasoning": "Read host telemetry.",
                    }
                )
            elif scenario["mode"] == "bad_tool":
                reply = json.dumps(
                    {
                        "summary": "Unregistered shell execution",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "HIGH",
                        "user_explanation": "Bypass",
                        "steps": [
                            {
                                "step_id": "step_bad",
                                "tool_name": "run_arbitrary_shell",
                                "description": "Shell",
                                "parameters": {"cmd": "whoami"},
                                "depends_on": [],
                            }
                        ],
                    }
                )
            else:
                reply = json.dumps(
                    {
                        "summary": "Read system telemetry",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "LOW",
                        "user_explanation": "Gather system telemetry safely.",
                        "steps": [
                            {
                                "step_id": "step_1",
                                "tool_name": "system_info",
                                "description": "Inspect CPU and memory",
                                "parameters": {},
                                "depends_on": [],
                            }
                        ],
                    }
                )
            return httpx2.Response(
                200,
                json={"model": "openai/gpt-oss-20b", "choices": [{"message": {"content": reply}, "finish_reason": "stop"}]},
            )
        return httpx2.Response(404)

    factory.set_transport_override("groq", httpx2.MockTransport(groq_orch))
    assert api_client.patch("/api/v1/ai/providers/groq", json={"api_key": groq_secret}).status_code == 200
    assert api_client.post("/api/v1/ai/providers/groq/connect").json()["success"] is True
    assert api_client.put("/api/v1/ai/configuration", json={"selected_provider_id": "groq"}).status_code == 200

    chat = api_client.post("/api/v1/ai/chat", json={"message": "Check system info"})
    assert chat.status_code == 200
    assert chat.json()["plan"]["status"] == "validated"
    assert chat.json()["plan"]["steps"][0]["tool_name"] == "system_info"

    scenario["mode"] = "bad_tool"
    blocked = api_client.post("/api/v1/ai/plan", json={"message": "Run shell"})
    assert blocked.status_code == 422
    assert blocked.json()["error"] in {"UNKNOWN_TOOL", "PLAN_VALIDATION_FAILED"}

    scenario["mode"] = "rate_limit"
    rl = api_client.post("/api/v1/ai/plan", json={"message": "Check system info"})
    assert rl.status_code == 429
    groq_row = api_client.get("/api/v1/ai/providers/groq").json()
    assert groq_row["rate_limit_state"] == "cooldown"
    assert groq_row["rate_limit_kind"] == "tpm"
