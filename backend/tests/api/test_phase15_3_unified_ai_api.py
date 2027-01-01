"""Phase 15.3 unified multi-provider lifecycle, concurrency, credential sync, and routing API tests."""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_phase15_3_lifecycle_disconnect_gate_vault_sync_isolation_and_orchestration(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    gem_key = "AIzaSyUnifiedApiGemini0011223344"
    groq_key = "gsk_UnifiedApiGroq0011223344"
    or_key = "sk-or-v1-UnifiedApiOpenRouter00112233"

    state = {"groq_error": None, "or_error": None}

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": [{"name": "llama3.2:1b", "size": 1_200_000_000}]})
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.4"})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            if body.get("stream"):
                return httpx2.Response(200, content=b'{"model":"llama3.2:1b","message":{"role":"assistant","content":"Local OK"},"done":true}\n')
            return httpx2.Response(200, json={"model": "llama3.2:1b", "message": {"role": "assistant", "content": "Local OK"}, "done": True})
        return httpx2.Response(404)

    def gemini_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}]},
            )
        if ":generateContent" in request.url.path:
            return httpx2.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "Gemini OK"}]}, "finishReason": "STOP"}]},
            )
        return httpx2.Response(404)

    def groq_handler(request: httpx2.Request) -> httpx2.Response:
        if state["groq_error"] == "quota":
            return httpx2.Response(
                429,
                headers={"retry-after": "3600", "x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": "0"},
                json={"error": {"message": f"Tokens per day (TPD) quota exhausted for {groq_key}"}},
            )
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"data": [{"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072, "active": True}]})
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            return httpx2.Response(200, json={"model": str(body["model"]), "choices": [{"message": {"content": "Groq OK"}, "finish_reason": "stop"}]})
        return httpx2.Response(404)

    def openrouter_handler(request: httpx2.Request) -> httpx2.Response:
        if state["or_error"] == "credits":
            return httpx2.Response(402, json={"error": {"message": f"Insufficient credits on {or_key}"}})
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"data": [{"id": "openrouter/free", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["temperature", "response_format"]}]},
            )
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            payload_text = json.dumps(body["messages"])
            if "Intent Classifier" in payload_text:
                content = json.dumps(
                    {
                        "intent": "SYSTEM_INFORMATION",
                        "confidence": 0.9,
                        "entities": {},
                        "required_parameters": [],
                        "missing_parameters": [],
                        "requires_clarification": False,
                        "clarification_question": None,
                        "reasoning": "Read host info",
                    }
                )
            elif "Plan" in payload_text or "tool" in payload_text.lower():
                content = json.dumps(
                    {
                        "summary": "Blocked Windows System32 inspect",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "LOW",
                        "user_explanation": "Inspect system directory.",
                        "steps": [
                            {
                                "step_id": "s1",
                                "tool_name": "filesystem_inspector",
                                "parameters": {"action": "stats", "path": "C:\\Windows\\System32"},
                                "description": "Blocked path",
                                "depends_on": [],
                            }
                        ],
                    }
                )
            else:
                content = "OpenRouter OK"
            return httpx2.Response(200, json={"model": "openrouter/free", "choices": [{"message": {"content": content}, "finish_reason": "stop"}]})
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    factory.set_transport_override("gemini", httpx2.MockTransport(gemini_handler))
    factory.set_transport_override("groq", httpx2.MockTransport(groq_handler))
    factory.set_transport_override("openrouter", httpx2.MockTransport(openrouter_handler))

    # 1. Connect all 4 providers & select models
    assert api_client.post("/api/v1/ai/providers/ollama/connect").json()["status"] == "connected"
    api_client.patch("/api/v1/ai/providers/ollama", json={"selected_model": "llama3.2:1b"})
    api_client.patch("/api/v1/ai/providers/gemini", json={"api_key": gem_key})
    assert api_client.post("/api/v1/ai/providers/gemini/connect").json()["status"] == "connected"
    api_client.patch("/api/v1/ai/providers/groq", json={"api_key": groq_key})
    assert api_client.post("/api/v1/ai/providers/groq/connect").json()["status"] == "connected"
    api_client.patch("/api/v1/ai/providers/openrouter", json={"api_key": or_key})
    assert api_client.post("/api/v1/ai/providers/openrouter/connect").json()["status"] == "connected"

    # 2. Disconnected local provider MUST NOT execute generation or streaming until reconnected!
    disc_ollama = api_client.post("/api/v1/ai/providers/ollama/disconnect")
    assert disc_ollama.status_code == 200
    assert disc_ollama.json()["connection_status"] == "disconnected"

    blocked_gen = api_client.post("/api/v1/ai/generate", json={"provider_id": "ollama", "prompt": "Should block"})
    assert blocked_gen.status_code == 403
    assert blocked_gen.json()["error"] == "PROVIDER_DISABLED"

    blocked_stream = api_client.post("/api/v1/ai/generate/stream", json={"provider_id": "ollama", "prompt": "Should block stream"})
    assert blocked_stream.status_code == 403

    # Reconnect restores Ollama generation cleanly without affecting any cloud provider
    assert api_client.post("/api/v1/ai/providers/ollama/connect").json()["status"] == "connected"
    assert api_client.post("/api/v1/ai/generate", json={"provider_id": "ollama", "prompt": "Hi"}).json()["content"] == "Local OK"

    # 3. Direct vault credential deletion via /settings/credentials/{key} invalidates Gemini's CONNECTED state!
    del_gem = api_client.delete("/api/v1/settings/credentials/ai.gemini.api_key")
    assert del_gem.status_code == 204
    gem_status = api_client.get("/api/v1/ai/providers/gemini").json()
    assert gem_status["has_api_key"] is False
    assert gem_status["is_available"] is False
    assert gem_status["connection_status"] == "unconfigured"
    gem_blocked = api_client.post("/api/v1/ai/generate", json={"provider_id": "gemini", "prompt": "Should fail"})
    assert gem_blocked.status_code == 422
    assert gem_blocked.json()["error"] == "PROVIDER_NOT_CONFIGURED"

    # Restore Gemini for isolation test
    api_client.patch("/api/v1/ai/providers/gemini", json={"api_key": gem_key})
    assert api_client.post("/api/v1/ai/providers/gemini/connect").json()["status"] == "connected"

    # 4. Provider failure/quota isolation: exhausting Groq & hitting 402 on OpenRouter MUST NOT corrupt Ollama or Gemini!
    state["groq_error"] = "quota"
    q_err = api_client.post("/api/v1/ai/generate", json={"provider_id": "groq", "prompt": "Fail quota"})
    assert q_err.status_code == 429
    assert q_err.json()["error"] == "FREE_QUOTA_EXHAUSTED"

    state["or_error"] = "credits"
    c_err = api_client.post("/api/v1/ai/generate", json={"provider_id": "openrouter", "prompt": "Fail credits"})
    assert c_err.status_code == 403
    assert c_err.json()["error"] == "PAID_PROVIDER_BLOCKED"

    assert api_client.get("/api/v1/ai/providers/groq").json()["connection_status"] == "quota_exhausted"
    assert api_client.get("/api/v1/ai/providers/openrouter").json()["connection_status"] == "error"
    assert api_client.get("/api/v1/ai/providers/ollama").json()["connection_status"] == "connected"
    assert api_client.get("/api/v1/ai/providers/gemini").json()["connection_status"] == "connected"
    assert api_client.post("/api/v1/ai/generate", json={"provider_id": "gemini", "prompt": "Still works"}).json()["content"] == "Gemini OK"

    # 5. Failure recovery + AIOrchestrator security gates across providers
    state["groq_error"] = None
    state["or_error"] = None
    assert api_client.post("/api/v1/ai/providers/groq/connect").json()["status"] == "connected"
    assert api_client.post("/api/v1/ai/providers/openrouter/connect").json()["status"] == "connected"

    api_client.put("/api/v1/ai/configuration", json={"selected_provider_id": "openrouter", "selected_model_id": "openrouter/free"})
    orch = api_client.post("/api/v1/ai/chat", json={"message": "Inspect System32"})
    assert orch.status_code == 200
    assert orch.json()["provider_id"] == "openrouter"
    assert orch.json()["plan"]["status"] == "blocked"
    assert orch.json()["plan"]["is_validated"] is False

    # Verify zero secret leakage across diagnostics & logs
    diag = api_client.get("/api/v1/system/diagnostics").text
    logs = api_client.get("/api/v1/logs?limit=100").text
    for secret in (gem_key, groq_key, or_key):
        assert secret not in diag
        assert secret not in logs


@pytest.mark.api
@pytest.mark.anyio
async def test_phase15_3_concurrent_probe_superseded_by_disconnect_does_not_resurrect_connected(
    api_client: TestClient,
) -> None:
    """Prove an in-flight connection probe cannot overwrite a concurrent disconnect/credential purge."""
    manager = api_client.app.state.ai_provider_manager  # type: ignore[union-attr]
    factory = manager.factory
    groq_secret = "gsk_ConcurrentRaceSecret0011223344"

    probe_started = asyncio.Event()
    allow_probe_finish = asyncio.Event()

    class _BarrierTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            if request.url.path.endswith("/models"):
                probe_started.set()
                await allow_probe_finish.wait()
                return httpx2.Response(
                    200,
                    json={"data": [{"id": "openai/gpt-oss-20b", "context_window": 131072, "active": True}]},
                )
            return httpx2.Response(404)

    factory.set_transport_override("groq", _BarrierTransport())
    api_client.patch("/api/v1/ai/providers/groq", json={"api_key": groq_secret})

    from app.ai.services import connection_service, provider_status_service
    from app.database.session import get_session_factory

    SessionFactory = get_session_factory()
    db_probe = SessionFactory()
    db_disc = SessionFactory()
    try:
        probe_task = asyncio.create_task(
            connection_service.test_provider_connection(db_probe, manager, "groq")
        )
        await asyncio.wait_for(probe_started.wait(), timeout=2.0)

        # Concurrently disconnect Groq while slow HTTP probe is waiting
        disc_resp = provider_status_service.disconnect_provider(db_disc, manager, "groq")
        assert disc_resp.connection_status.value == "unconfigured"
        assert disc_resp.has_api_key is False

        allow_probe_finish.set()
        probe_result = await probe_task
        assert probe_result.success is False
        assert probe_result.details.get("superseded") is True

        # Persisted state MUST remain unconfigured & unavailable (never overwritten with CONNECTED!)
        final_status = api_client.get("/api/v1/ai/providers/groq").json()
        assert final_status["connection_status"] == "unconfigured"
        assert final_status["is_available"] is False
        assert final_status["has_api_key"] is False
    finally:
        db_probe.close()
        db_disc.close()
