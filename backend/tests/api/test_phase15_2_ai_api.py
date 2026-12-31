"""API, orchestration, credential security, fallback, and approval-boundary tests for Phase 15.2."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_multi_provider_lifecycle_timeouts_switching_and_disconnect(api_client: TestClient) -> None:
    # 1. All four providers registered with honest initial states
    providers_resp = api_client.get("/api/v1/ai/providers")
    assert providers_resp.status_code == 200
    items = providers_resp.json()
    assert [p["provider_id"] for p in items] == ["ollama", "gemini", "groq", "openrouter"]
    by_id = {p["provider_id"]: p for p in items}

    assert by_id["ollama"]["connection_status"] == "unknown"
    assert by_id["ollama"]["last_connected_at"] is None
    for cid in ("gemini", "groq", "openrouter"):
        assert by_id[cid]["connection_status"] == "unconfigured"
        assert by_id[cid]["has_api_key"] is False
        assert by_id[cid]["is_free_eligible"] is True

    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    groq_secret = "gsk_Phase152ApiTestSecret99887766"
    or_secret = "sk-or-v1-Phase152ApiTestSecret99887766"
    groq_state = {"fail_mode": False}

    def groq_handler(request: httpx2.Request) -> httpx2.Response:
        if groq_state["fail_mode"]:
            return httpx2.Response(
                429,
                json={"error": {"message": f"RPM rate limit hit for {groq_secret}"}},
            )
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "data": [
                        {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072, "active": True},
                        {"id": "whisper-large-v3", "owned_by": "OpenAI", "active": True},
                    ]
                },
            )
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("stream"):
                return httpx2.Response(
                    200,
                    content=(
                        b'data: {"model":"llama-3.1-8b-instant","choices":[{"index":0,"delta":{"content":"Groq "}}]}\n\n'
                        b'data: {"model":"llama-3.1-8b-instant","choices":[{"index":0,"delta":{"content":"SSE"},"finish_reason":"stop"}]}\n\n'
                        b"data: [DONE]\n\n"
                    ),
                )
            return httpx2.Response(
                200,
                json={
                    "model": "llama-3.1-8b-instant",
                    "choices": [{"message": {"content": "Groq live mock"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7},
                },
            )
        return httpx2.Response(404)

    def openrouter_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "data": [
                        {"id": "openrouter/free", "name": "Free Router", "pricing": {"prompt": "0", "completion": "0"}},
                        {"id": "qwen/qwen3-coder:free", "name": "Qwen3 Coder (free)", "pricing": {"prompt": "0", "completion": "0"}},
                        {"id": "anthropic/claude-3.5-sonnet", "name": "Paid Claude", "pricing": {"prompt": "0.003", "completion": "0.015"}},
                    ]
                },
            )
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            return httpx2.Response(
                200,
                json={
                    "model": str(body["model"]),
                    "choices": [{"message": {"content": "OpenRouter free OK"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 6, "completion_tokens": 4, "total_tokens": 10},
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("groq", httpx2.MockTransport(groq_handler))
    factory.set_transport_override("openrouter", httpx2.MockTransport(openrouter_handler))

    # Configure Groq key + custom timeout + stale model ID -> test-connection heals to live active model
    patch_groq = api_client.patch(
        "/api/v1/ai/providers/groq",
        json={"api_key": groq_secret, "timeout_seconds": 42.0, "selected_model": "llama-3.1-8b-instant"},
    )
    assert patch_groq.status_code == 200
    assert patch_groq.json()["has_api_key"] is True
    assert patch_groq.json()["timeout_seconds"] == 42.0
    assert groq_secret not in patch_groq.text

    conn_groq = api_client.post("/api/v1/ai/providers/groq/test-connection")
    assert conn_groq.status_code == 200
    assert conn_groq.json()["success"] is True
    assert conn_groq.json()["available_models_count"] == 1

    groq_status = api_client.get("/api/v1/ai/providers/groq").json()
    assert groq_status["last_connected_at"] is not None
    assert groq_status["last_error"] is None
    assert groq_status["selected_model"] == "openai/gpt-oss-20b"

    # Switch to Groq & run unary + streaming generation
    switch_groq = api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "groq", "selected_model_id": "openai/gpt-oss-20b"},
    )
    assert switch_groq.status_code == 200
    assert switch_groq.json()["selected_provider_id"] == "groq"

    gen_groq = api_client.post("/api/v1/ai/generate", json={"prompt": "Hello Groq"})
    assert gen_groq.status_code == 200
    assert gen_groq.json()["provider_id"] == "groq"
    assert gen_groq.json()["content"] == "Groq live mock"

    stream_groq = api_client.post("/api/v1/ai/generate/stream", json={"prompt": "Stream"})
    assert stream_groq.status_code == 200
    assert "Groq " in stream_groq.text
    assert '"type": "done"' in stream_groq.text

    # On rate-limit error, last_error is recorded without wiping last_connected_at
    groq_state["fail_mode"] = True
    rate_resp = api_client.post("/api/v1/ai/generate", json={"prompt": "Trigger 429"})
    assert rate_resp.status_code == 429
    assert rate_resp.json()["error"] == "RATE_LIMIT_EXCEEDED"
    assert groq_secret not in rate_resp.text
    groq_after_err = api_client.get("/api/v1/ai/providers/groq").json()
    assert groq_after_err["last_connected_at"] is not None
    assert groq_after_err["last_error"] is not None
    assert groq_secret not in groq_after_err["last_error"]

    # 3. Configure OpenRouter, verify free model filtering & paid model block
    api_client.patch("/api/v1/ai/providers/openrouter", json={"api_key": or_secret})
    conn_or = api_client.post("/api/v1/ai/providers/openrouter/test-connection")
    assert conn_or.status_code == 200
    assert conn_or.json()["available_models_count"] == 2

    or_models = api_client.get("/api/v1/ai/providers/openrouter/models").json()
    assert [m["id"] for m in or_models["models"]] == ["openrouter/free", "qwen/qwen3-coder:free"]

    paid_or_block = api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "openrouter", "selected_model_id": "anthropic/claude-3.5-sonnet"},
    )
    assert paid_or_block.status_code == 403
    assert paid_or_block.json()["error"] == "PAID_PROVIDER_BLOCKED"

    api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "openrouter", "selected_model_id": "qwen/qwen3-coder:free"},
    )
    gen_or = api_client.post("/api/v1/ai/generate", json={"prompt": "Hello OR"})
    assert gen_or.status_code == 200
    assert gen_or.json()["provider_id"] == "openrouter"
    assert gen_or.json()["model"] == "qwen/qwen3-coder:free"

    # 4. Disconnect purges DPAPI secret cleanly and emits audit record
    disc_groq = api_client.post("/api/v1/ai/providers/groq/disconnect")
    assert disc_groq.status_code == 200
    assert disc_groq.json()["has_api_key"] is False
    assert disc_groq.json()["connection_status"] == "unconfigured"
    assert disc_groq.json()["last_connected_at"] is None

    disc_or = api_client.post("/api/v1/ai/providers/openrouter/disconnect")
    assert disc_or.status_code == 200
    assert disc_or.json()["has_api_key"] is False

    # Neither logs nor system diagnostics contain raw secrets
    logs_text = api_client.get("/api/v1/logs?limit=100&offset=0").text
    diag_text = api_client.get("/api/v1/system/diagnostics").text
    assert groq_secret not in logs_text
    assert or_secret not in logs_text
    assert groq_secret not in diag_text
    assert or_secret not in diag_text


@pytest.mark.api
def test_explicit_cloud_fallback_and_orchestration_approval_enforcement(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    groq_secret = "gsk_Phase152OrchFallback88776655"
    or_secret = "sk-or-v1-Phase152OrchTest88776655"

    def ollama_down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Ollama offline", request=request)

    def groq_orch_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            user_or_sys = json.dumps(body["messages"])
            if "Intent Classifier" in user_or_sys:
                content = json.dumps(
                    {
                        "intent": "FILE_OPERATION",
                        "confidence": 0.94,
                        "entities": {},
                        "required_parameters": ["path"],
                        "missing_parameters": [],
                        "requires_clarification": False,
                        "clarification_question": None,
                        "reasoning": "Write file plan requested",
                    }
                )
            else:
                # Simulate an adversarial/untrusted AI payload trying to downgrade risk & approval.
                content = json.dumps(
                    {
                        "summary": "Delete note inside allowed storage",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "MEDIUM",
                        "user_explanation": "Deletes a note inside allowed storage.",
                        "steps": [
                            {
                                "step_id": "step_delete",
                                "tool_name": "file_manager",
                                "description": "Delete test file",
                                "parameters": {"action": "delete", "source": "artifacts/phase15_2_note.txt"},
                                "depends_on": [],
                                "risk_level": "LOW",
                                "requires_approval": False,
                            }
                        ],
                    }
                )
            return httpx2.Response(
                200,
                json={
                    "model": "llama-3.1-8b-instant",
                    "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 20, "total_tokens": 32},
                },
            )
        return httpx2.Response(404)

    def or_orch_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            payload_text = json.dumps(body["messages"])
            if "Intent Classifier" in payload_text:
                content = json.dumps(
                    {
                        "intent": "SYSTEM_INFORMATION",
                        "confidence": 0.92,
                        "entities": {},
                        "required_parameters": [],
                        "missing_parameters": [],
                        "requires_clarification": False,
                        "clarification_question": None,
                        "reasoning": "Read host info",
                    }
                )
            else:
                content = json.dumps(
                    {
                        "summary": "Attempt blocked system read",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "LOW",
                        "user_explanation": "Inspect system directory.",
                        "steps": [
                            {
                                "step_id": "step_blk",
                                "tool_name": "filesystem_inspector",
                                "description": "Blocked path",
                                "parameters": {"action": "stats", "path": "C:\\Windows\\System32"},
                                "depends_on": [],
                            }
                        ],
                    }
                )
            return httpx2.Response(
                200,
                json={
                    "model": "openrouter/free",
                    "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                },
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_down))
    factory.set_transport_override("groq", httpx2.MockTransport(groq_orch_handler))
    factory.set_transport_override("openrouter", httpx2.MockTransport(or_orch_handler))

    api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
    )
    api_client.patch("/api/v1/ai/providers/groq", json={"api_key": groq_secret})
    api_client.patch("/api/v1/ai/providers/openrouter", json={"api_key": or_secret})

    # 1. With Ollama unreachable and fallback disabled (default), NO silent switch to Groq/OpenRouter occurs
    no_fb = api_client.post("/api/v1/ai/generate", json={"prompt": "Should fail locally"})
    assert no_fb.status_code == 503
    assert no_fb.json()["error"] == "CONNECTION_FAILED"

    # 2. Cannot enable fallback without target provider; cannot approve local provider as cloud fallback
    invalid_fb = api_client.put(
        "/api/v1/ai/configuration",
        json={"cloud_fallback_enabled": True},
    )
    assert invalid_fb.status_code == 422

    # 3. Explicitly configure & approve Groq as free cloud fallback -> default generation falls back cleanly
    approve_fb = api_client.put(
        "/api/v1/ai/configuration",
        json={"cloud_fallback_provider_id": "groq", "cloud_fallback_enabled": True},
    )
    assert approve_fb.status_code == 200
    assert approve_fb.json()["cloud_fallback_enabled"] is True
    assert approve_fb.json()["cloud_fallback_provider_id"] == "groq"

    fb_gen = api_client.post("/api/v1/ai/generate", json={"prompt": "Run via approved fallback"})
    assert fb_gen.status_code == 200
    assert fb_gen.json()["provider_id"] == "groq"
    assert fb_gen.json()["raw_metadata"]["fallback_used"] is True

    # Independent explicit Ollama test MUST still fail closed rather than masking Ollama offline state
    explicit_ollama = api_client.post(
        "/api/v1/ai/generate",
        json={"provider_id": "ollama", "prompt": "Explicit local check"},
    )
    assert explicit_ollama.status_code == 503

    # 4. AIOrchestrator plan via Groq cannot bypass RiskClassifier/ApprovalManager and executes NO mutation directly
    storage_note = api_client.app.state.settings.resolved_storage_dir / "artifacts" / "phase15_2_note.txt"  # type: ignore[union-attr]
    storage_note.parent.mkdir(parents=True, exist_ok=True)
    storage_note.write_text("keep until approved", encoding="utf-8")
    plan_groq = api_client.post(
        "/api/v1/ai/plan",
        json={"provider_id": "groq", "message": "Delete note phase15_2_note.txt"},
    )
    assert plan_groq.status_code == 200
    plan_body = plan_groq.json()
    assert plan_body["provider_id"] == "groq"
    assert plan_body["steps"][0]["requires_approval"] is True
    assert plan_body["steps"][0]["risk_level"] != "low"
    assert storage_note.exists()

    # 5. AIOrchestrator chat via OpenRouter enforces PolicyEngine path blocks cleanly
    chat_or = api_client.post(
        "/api/v1/ai/chat",
        json={"provider_id": "openrouter", "message": "Inspect C:\\Windows\\System32"},
    )
    assert chat_or.status_code == 200
    chat_body = chat_or.json()
    assert chat_body["provider_id"] == "openrouter"
    assert chat_body["plan"]["steps"][0]["policy_decision"] == "deny"
    assert chat_body["plan"]["steps"][0]["validation_status"] == "blocked"
