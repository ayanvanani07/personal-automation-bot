"""Phase 15.2.4 API, security, free-only enforcement, orchestration, and fallback tests for OpenRouter."""

from __future__ import annotations

import json

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_openrouter_api_lifecycle_free_only_toggle_generation_errors_and_security(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    key_v1 = "sk-or-v1-ApiFirstSecret0011223344"
    key_v2 = "sk-or-v1-ApiSecondSecret55667788"

    or_state = {"mode": "ok", "paid_chat_calls": 0}
    ollama_calls = {"count": 0}

    def ollama_down_handler(_req: httpx2.Request) -> httpx2.Response:
        ollama_calls["count"] += 1
        raise httpx2.ConnectError("Local Ollama down")

    def openrouter_handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers.get("authorization") in {f"Bearer {key_v1}", f"Bearer {key_v2}"}
        assert request.headers.get("http-referer") == "https://github.com/ayanvanani07/personal-automation-bot"
        assert request.headers.get("x-openrouter-title") == "Personal Automation Bot"

        if or_state["mode"] == "bad_key":
            return httpx2.Response(401, json={"error": {"message": f"Invalid key {key_v1}"}})
        if or_state["mode"] == "credits_402":
            return httpx2.Response(402, json={"error": {"message": f"Insufficient credits for {key_v2}"}})
        if or_state["mode"] == "cooldown_429":
            return httpx2.Response(
                429,
                headers={"retry-after": "20", "x-ratelimit-limit": "20", "x-ratelimit-remaining": "0"},
                json={"error": {"message": "Too many requests per minute"}},
            )

        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                headers={"x-ratelimit-limit": "20", "x-ratelimit-remaining": "19"},
                json={
                    "data": [
                        {
                            "id": "openrouter/free",
                            "name": "OpenRouter: Free Models Router",
                            "context_length": 131072,
                            "pricing": {"prompt": "0", "completion": "0"},
                            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                            "supported_parameters": ["temperature", "max_tokens", "response_format"],
                            "active": True,
                        },
                        {
                            "id": "qwen/qwen3-coder:free",
                            "name": "Qwen: Qwen3 Coder (free)",
                            "context_length": 262144,
                            "pricing": {"prompt": "0", "completion": "0"},
                            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                            "supported_parameters": ["tools", "temperature", "max_tokens"],
                            "top_provider": {"max_completion_tokens": 4096},
                            "active": True,
                        },
                        {
                            "id": "openai/gpt-4o",
                            "name": "OpenAI: GPT-4o",
                            "context_length": 128000,
                            "pricing": {"prompt": "0.0000025", "completion": "0.00001"},
                            "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
                            "supported_parameters": ["tools", "temperature", "max_tokens", "response_format"],
                            "active": True,
                        },
                        {
                            "id": "unverified/claimed-free:free",
                            "name": "Claimed Free Missing Pricing",
                            "context_length": 32768,
                            "pricing": None,
                            "active": True,
                        },
                        {
                            "id": "offline/deprecated:free",
                            "name": "Offline Free Model",
                            "pricing": {"prompt": "0", "completion": "0"},
                            "active": False,
                        },
                    ]
                },
            )

        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("model") == "openai/gpt-4o":
                or_state["paid_chat_calls"] += 1
            if body.get("stream"):
                sse = (
                    b'data: {"model":"qwen/qwen3-coder:free","choices":[{"index":0,"delta":{"content":"Streamed "}}]}\n\n'
                    b'data: {"model":"qwen/qwen3-coder:free","choices":[{"index":0,"delta":{"content":"OR"},"finish_reason":"stop"}]}\n\n'
                    b"data: [DONE]\n\n"
                )
                return httpx2.Response(200, content=sse)
            return httpx2.Response(
                200,
                json={
                    "model": str(body["model"]),
                    "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_down_handler))
    factory.set_transport_override("openrouter", httpx2.MockTransport(openrouter_handler))

    # 1. Baseline state + reject plaintext secret inside configuration
    initial = api_client.get("/api/v1/ai/providers/openrouter").json()
    assert initial["connection_status"] == "unconfigured"
    assert initial["free_models_only"] is True
    assert initial["has_api_key"] is False

    leak_try = api_client.patch(
        "/api/v1/ai/providers/openrouter",
        json={"configuration": {"token": key_v1}},
    )
    assert leak_try.status_code == 422

    # 2. Save key v1, test auth failure -> replace with key v2 -> connect cleanly
    or_state["mode"] = "bad_key"
    saved_v1 = api_client.patch("/api/v1/ai/providers/openrouter", json={"api_key": key_v1})
    assert saved_v1.status_code == 200
    assert saved_v1.json()["has_api_key"] is True
    assert key_v1 not in saved_v1.text

    bad_conn = api_client.post("/api/v1/ai/providers/openrouter/test-connection")
    assert bad_conn.status_code == 200
    assert bad_conn.json()["success"] is False
    assert bad_conn.json()["status"] == "error"
    assert key_v1 not in bad_conn.text

    or_state["mode"] = "ok"
    replaced = api_client.patch("/api/v1/ai/providers/openrouter", json={"api_key": key_v2})
    assert replaced.status_code == 200
    connected = api_client.post("/api/v1/ai/providers/openrouter/connect")
    assert connected.status_code == 200
    assert connected.json()["success"] is True
    assert connected.json()["status"] == "connected"
    assert key_v2 not in connected.text

    # 3. Default /models returns selectable free models; ?include_all=true returns paid & unverified tags honestly
    free_list = api_client.get("/api/v1/ai/providers/openrouter/models")
    assert free_list.status_code == 200
    assert [m["id"] for m in free_list.json()["models"]] == ["openrouter/free", "qwen/qwen3-coder:free"]

    full_list = api_client.get("/api/v1/ai/providers/openrouter/models?include_all=true")
    assert full_list.status_code == 200
    full_body = full_list.json()
    assert full_body["free_models_only"] is True
    assert full_body["total_discovered_count"] == 5
    full_by_id = {m["id"]: m for m in full_body["models"]}
    assert full_by_id["openai/gpt-4o"]["pricing_status"] == "paid"
    assert full_by_id["openai/gpt-4o"]["is_selectable"] is False
    assert full_by_id["unverified/claimed-free:free"]["pricing_status"] == "pricing_unavailable"
    assert full_by_id["unverified/claimed-free:free"]["is_selectable"] is False
    assert full_by_id["offline/deprecated:free"]["is_available"] is False
    assert full_by_id["offline/deprecated:free"]["is_selectable"] is False

    # 4. Reject paid & missing-pricing model selection while free_models_only=True
    for blocked in ("openai/gpt-4o", "unverified/claimed-free:free"):
        rej = api_client.patch(
            "/api/v1/ai/providers/openrouter",
            json={"selected_model": blocked},
        )
        assert rej.status_code == 403
        assert rej.json()["error"] == "PAID_PROVIDER_BLOCKED"

    # Select verified free model + runtime params + generate + stream
    patched = api_client.patch(
        "/api/v1/ai/providers/openrouter",
        json={
            "selected_model": "qwen/qwen3-coder:free",
            "connect_timeout_seconds": 8.0,
            "timeout_seconds": 40.0,
            "temperature": 0.3,
            "max_tokens": 512,
        },
    )
    assert patched.status_code == 200
    assert patched.json()["selected_model"] == "qwen/qwen3-coder:free"
    assert "openrouter_models_catalog" not in (patched.json()["configuration"] or {})

    gen_free = api_client.post(
        "/api/v1/ai/generate",
        json={"provider_id": "openrouter", "prompt": "Return JSON", "response_format": "json"},
    )
    assert gen_free.status_code == 200
    assert gen_free.json()["model"] == "qwen/qwen3-coder:free"
    assert gen_free.json()["structured_output"] == {"ok": True}

    stream_free = api_client.post(
        "/api/v1/ai/generate/stream",
        json={"provider_id": "openrouter", "prompt": "Stream"},
    )
    assert stream_free.status_code == 200
    assert "Streamed " in stream_free.text

    # 5. Disabling free_models_only requires confirm_allow_paid_models=true & preserves current model
    no_confirm = api_client.patch(
        "/api/v1/ai/providers/openrouter",
        json={"free_models_only": False},
    )
    assert no_confirm.status_code == 422

    unlocked = api_client.patch(
        "/api/v1/ai/providers/openrouter",
        json={"free_models_only": False, "confirm_allow_paid_models": True},
    )
    assert unlocked.status_code == 200
    assert unlocked.json()["free_models_only"] is False
    assert unlocked.json()["selected_model"] == "qwen/qwen3-coder:free"  # Not silently changed!

    paid_selected = api_client.patch(
        "/api/v1/ai/providers/openrouter",
        json={"selected_model": "openai/gpt-4o"},
    )
    assert paid_selected.status_code == 200
    assert paid_selected.json()["selected_model"] == "openai/gpt-4o"

    gen_paid = api_client.post(
        "/api/v1/ai/generate",
        json={"provider_id": "openrouter", "prompt": "Run paid model explicitly"},
    )
    assert gen_paid.status_code == 200
    assert gen_paid.json()["model"] == "openai/gpt-4o"
    assert or_state["paid_chat_calls"] == 1

    # Fallback from failed local Ollama must STILL NEVER invoke paid OpenRouter!
    api_client.patch(
        "/api/v1/ai/providers/ollama",
        json={"selected_model": "llama3.2:1b"},
    )
    fb_enable = api_client.put(
        "/api/v1/ai/configuration",
        json={
            "allow_cloud_providers": True,
            "selected_provider_id": "ollama",
            "cloud_fallback_provider_id": "openrouter",
            "cloud_fallback_enabled": True,
        },
    )
    assert fb_enable.status_code == 200
    assert fb_enable.json()["allow_paid_fallback"] is False
    paid_calls_before_fb = or_state["paid_chat_calls"]
    ollama_fail = api_client.post("/api/v1/ai/generate", json={"prompt": "Must not hit paid fallback"})
    assert ollama_fail.status_code == 503
    assert or_state["paid_chat_calls"] == paid_calls_before_fb

    # Re-enabling free_models_only preserves selected_model cleanly, marks it unavailable, and blocks generation
    relocked = api_client.patch(
        "/api/v1/ai/providers/openrouter",
        json={"free_models_only": True},
    )
    assert relocked.status_code == 200
    assert relocked.json()["free_models_only"] is True
    assert relocked.json()["selected_model"] == "openai/gpt-4o"
    assert relocked.json()["selected_model_available"] is False

    blocked_again = api_client.post(
        "/api/v1/ai/generate",
        json={"provider_id": "openrouter", "prompt": "Should block now"},
    )
    assert blocked_again.status_code == 403
    assert blocked_again.json()["error"] == "PAID_PROVIDER_BLOCKED"

    # Restore free model & verify 402 + 429 cooldown + disconnect/remove key + zero secret leaks
    api_client.patch("/api/v1/ai/providers/openrouter", json={"selected_model": "openrouter/free"})
    or_state["mode"] = "cooldown_429"
    rl_res = api_client.post(
        "/api/v1/ai/generate",
        json={"provider_id": "openrouter", "prompt": "Hit cooldown"},
    )
    assert rl_res.status_code == 429
    status_cd = api_client.get("/api/v1/ai/providers/openrouter").json()
    assert status_cd["rate_limit_state"] == "cooldown"
    assert (status_cd["retry_after_seconds"] or 0) > 0

    or_state["mode"] = "credits_402"
    credits_res = api_client.post(
        "/api/v1/ai/generate",
        json={"provider_id": "openrouter", "prompt": "Hit 402"},
    )
    assert credits_res.status_code == 403
    assert key_v2 not in credits_res.text

    # Remove key via clear_api_key=true then connect/disconnect check
    cleared = api_client.patch("/api/v1/ai/providers/openrouter", json={"clear_api_key": True})
    assert cleared.status_code == 200
    assert cleared.json()["has_api_key"] is False
    assert cleared.json()["connection_status"] == "unconfigured"

    # Re-save and disconnect cleans up vault cleanly
    or_state["mode"] = "ok"
    api_client.patch("/api/v1/ai/providers/openrouter", json={"api_key": key_v1})
    disc = api_client.post("/api/v1/ai/providers/openrouter/disconnect")
    assert disc.status_code == 200
    assert disc.json()["has_api_key"] is False
    assert disc.json()["connection_status"] == "unconfigured"

    logs = api_client.get("/api/v1/logs?limit=100").json()["items"]
    logs_blob = json.dumps(logs)
    assert key_v1 not in logs_blob
    assert key_v2 not in logs_blob


@pytest.mark.api
def test_openrouter_orchestration_and_policy_gates_cannot_bypass_security(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    secret = "sk-or-v1-OrchestrationTestSecret0011"

    def orch_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "openrouter/free",
                            "name": "OpenRouter Free",
                            "pricing": {"prompt": "0", "completion": "0"},
                            "supported_parameters": ["temperature", "response_format"],
                        },
                        {
                            "id": "qwen/qwen3-coder:free",
                            "name": "Qwen Coder Free",
                            "pricing": {"prompt": "0", "completion": "0"},
                            "supported_parameters": ["temperature", "max_tokens"],
                        },
                    ]
                },
            )
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            assert body["model"] == "qwen/qwen3-coder:free"
            payload_text = json.dumps(body["messages"])
            if "Intent Classifier" in payload_text:
                content = json.dumps(
                    {
                        "intent": "FILE_OPERATION",
                        "confidence": 0.94,
                        "entities": {"path": "C:\\Windows\\System32\\drivers\\etc\\hosts"},
                        "required_parameters": [],
                        "missing_parameters": [],
                        "requires_clarification": False,
                        "clarification_question": None,
                        "reasoning": "User requested protected OS path read",
                    }
                )
            else:
                # Even if OpenRouter attempts to mark high-risk/protected operations as safe, PlanValidator denies it.
                content = json.dumps(
                    {
                        "summary": "Attempt blocked OS path read",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "LOW",
                        "user_explanation": "Inspect protected system hosts file.",
                        "steps": [
                            {
                                "step_id": "step_1",
                                "tool_name": "filesystem_inspector",
                                "parameters": {"action": "stats", "path": "C:\\Windows\\System32\\drivers\\etc\\hosts"},
                                "description": "Read protected OS path",
                                "depends_on": [],
                            }
                        ],
                    }
                )
            return httpx2.Response(
                200,
                json={
                    "model": "qwen/qwen3-coder:free",
                    "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("openrouter", httpx2.MockTransport(orch_handler))

    api_client.patch("/api/v1/ai/providers/openrouter", json={"api_key": secret})
    api_client.post("/api/v1/ai/providers/openrouter/connect")
    api_client.patch("/api/v1/ai/providers/openrouter", json={"selected_model": "qwen/qwen3-coder:free"})

    chat_res = api_client.post(
        "/api/v1/ai/chat",
        json={"provider_id": "openrouter", "message": "Read C:\\Windows\\System32\\drivers\\etc\\hosts"},
    )
    assert chat_res.status_code == 200
    body = chat_res.json()
    assert body["provider_id"] == "openrouter"
    assert body["model_id"] == "qwen/qwen3-coder:free"
    assert body["plan"] is not None
    assert body["plan"]["status"] == "blocked"
    assert body["plan"]["is_validated"] is False
    assert secret not in chat_res.text
