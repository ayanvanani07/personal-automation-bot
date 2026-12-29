"""API tests for /api/v1/ai provider configuration, discovery, generation, streaming, and security."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_ai_endpoints_ollama_primary_and_gemini_optional_flow(api_client: TestClient) -> None:
    # 1. Initial defaults: Ollama selected locally, connection NOT faked as connected
    providers_resp = api_client.get("/api/v1/ai/providers")
    assert providers_resp.status_code == 200
    providers = {p["provider_id"]: p for p in providers_resp.json()}
    assert providers["ollama"]["connection_status"] == "unknown"
    assert providers["ollama"]["is_available"] is False
    assert providers["ollama"]["requires_api_key"] is False
    assert providers["gemini"]["connection_status"] == "unconfigured"
    assert providers["gemini"]["has_api_key"] is False

    cfg_resp = api_client.get("/api/v1/ai/configuration")
    assert cfg_resp.status_code == 200
    cfg = cfg_resp.json()
    assert cfg["selected_provider_id"] == "ollama"
    assert cfg["zero_cost_policy_enforced"] is True
    assert cfg["allow_paid_fallback"] is False

    # Inject mock transports onto active AIProviderFactory (no real Ollama or Google calls)
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/tags":
            return httpx2.Response(
                200,
                json={"models": [{"name": "llama3.2:1b", "size": 1_300_000_000, "details": {"parameter_size": "1B"}}]},
            )
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.1"})
        if request.url.path == "/api/pull":
            return httpx2.Response(200, json={"status": "success"})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            if body.get("stream"):
                return httpx2.Response(
                    200,
                    content=(
                        b'{"model":"llama3.2:1b","message":{"role":"assistant","content":"Local "},"done":false}\n'
                        b'{"model":"llama3.2:1b","message":{"role":"assistant","content":"OK"},"done":true,"done_reason":"stop"}\n'
                    ),
                )
            return httpx2.Response(
                200,
                json={"model": "llama3.2:1b", "message": {"role": "assistant", "content": "Ollama response"}, "done": True},
            )
        return httpx2.Response(404)

    gemini_secret = "AIzaApiTestSecretToken99887766"
    gemini_quota_fail = {"exhausted": False}

    def gemini_handler(request: httpx2.Request) -> httpx2.Response:
        assert gemini_secret not in str(request.url)
        if gemini_quota_fail["exhausted"]:
            return httpx2.Response(
                429,
                json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Exceeded free_tier daily quota."}},
            )
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "models": [
                        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
                    ]
                },
            )
        if request.url.path.endswith(":generateContent"):
            return httpx2.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "Gemini OK"}]}, "finishReason": "STOP"}]},
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    factory.set_transport_override("gemini", httpx2.MockTransport(gemini_handler))

    # 2. Ollama connection test, discovery, explicit consent pull, model selection & generate
    conn_resp = api_client.post("/api/v1/ai/providers/ollama/test-connection")
    assert conn_resp.status_code == 200
    assert conn_resp.json()["success"] is True
    assert conn_resp.json()["status"] == "connected"

    models_resp = api_client.get("/api/v1/ai/models")
    assert models_resp.status_code == 200
    models_body = models_resp.json()
    assert [m["id"] for m in models_body["models"]] == ["llama3.2:1b"]
    assert models_body["hardware"]["total_ram_gb"] > 0
    assert len(models_body["recommendations"]) >= 1

    pull_denied = api_client.post(
        "/api/v1/ai/providers/ollama/models/pull",
        json={"model": "llama3.2:1b", "confirm_download": False},
    )
    assert pull_denied.status_code == 422

    pull_ok = api_client.post(
        "/api/v1/ai/providers/ollama/models/pull",
        json={"model": "llama3.2:1b", "confirm_download": True},
    )
    assert pull_ok.status_code == 200
    assert pull_ok.json()["completed"] is True

    put_cfg = api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "ollama", "selected_model_id": "llama3.2:1b"},
    )
    assert put_cfg.status_code == 200
    assert put_cfg.json()["selected_model_id"] == "llama3.2:1b"

    gen_resp = api_client.post("/api/v1/ai/generate", json={"prompt": "Hello"})
    assert gen_resp.status_code == 200
    assert gen_resp.json()["content"] == "Ollama response"

    stream_resp = api_client.post("/api/v1/ai/generate/stream", json={"prompt": "Stream"})
    assert stream_resp.status_code == 200
    assert '"Local "' in stream_resp.text
    assert '"type": "done"' in stream_resp.text

    # 3. Gemini credential storage (never exposed in responses or logs) & free model policy
    patch_gem = api_client.patch(
        "/api/v1/ai/providers/gemini",
        json={"api_key": gemini_secret},
    )
    assert patch_gem.status_code == 200
    assert patch_gem.json()["has_api_key"] is True
    assert gemini_secret not in patch_gem.text

    gem_conn = api_client.post("/api/v1/ai/providers/gemini/test-connection")
    assert gem_conn.status_code == 200
    assert gem_conn.json()["available_models_count"] == 1  # paid Pro model hidden

    paid_model_block = api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "gemini", "selected_model_id": "gemini-2.5-pro"},
    )
    assert paid_model_block.status_code == 403
    assert paid_model_block.json()["error"] == "PAID_PROVIDER_BLOCKED"

    gem_select = api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "gemini", "selected_model_id": "gemini-2.5-flash"},
    )
    assert gem_select.status_code == 200

    gem_gen = api_client.post("/api/v1/ai/generate", json={"prompt": "Hello cloud"})
    assert gem_gen.status_code == 200
    assert gem_gen.json()["content"] == "Gemini OK"

    # 4. Quota exhaustion emits WebSocket event, fails closed with 429, never leaks key
    with api_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["event_type"] == "connected"
        gemini_quota_fail["exhausted"] = True
        quota_resp = api_client.post("/api/v1/ai/generate", json={"prompt": "Exhaust quota"})
        assert quota_resp.status_code == 429
        assert quota_resp.json()["error"] == "FREE_QUOTA_EXHAUSTED"
        assert gemini_secret not in quota_resp.text

        ws_event = ws.receive_json()
        assert ws_event["event_type"] == "ai.provider_quota_exhausted"

    # 5. Clear Gemini API key & switch manually back to Ollama
    clear_gem = api_client.patch(
        "/api/v1/ai/providers/gemini",
        json={"clear_api_key": True},
    )
    assert clear_gem.status_code == 200
    assert clear_gem.json()["has_api_key"] is False
    assert clear_gem.json()["connection_status"] == "unconfigured"

    switch_back = api_client.put(
        "/api/v1/ai/configuration",
        json={"selected_provider_id": "ollama"},
    )
    assert switch_back.status_code == 200
    assert switch_back.json()["selected_provider_id"] == "ollama"

    # Audit logs must never contain the raw Gemini secret
    logs_resp = api_client.get("/api/v1/logs?limit=50&offset=0")
    assert logs_resp.status_code == 200
    assert gemini_secret not in logs_resp.text


@pytest.mark.api
def test_ai_security_boundaries_and_paid_model_blocks(api_client: TestClient) -> None:
    # Cannot pass API keys into Ollama or into non-secret configuration JSON
    ollama_key_attempt = api_client.patch(
        "/api/v1/ai/providers/ollama",
        json={"api_key": "should-fail-local"},
    )
    assert ollama_key_attempt.status_code == 422

    secret_cfg_attempt = api_client.patch(
        "/api/v1/ai/providers/gemini",
        json={"configuration": {"gemini_api_key": "AIzaShouldBeRejected12345"}},
    )
    assert secret_cfg_attempt.status_code == 422

    # Cannot disable zero-cost safeguards via remote Ollama :cloud tag or paid Gemini model
    cloud_tag = api_client.patch(
        "/api/v1/ai/providers/ollama",
        json={"selected_model": "llama3.2:cloud"},
    )
    assert cloud_tag.status_code == 403
    assert cloud_tag.json()["error"] == "PAID_PROVIDER_BLOCKED"

    # Connection failure on Ollama emits ai.provider_connection_failed over WS and does NOT fake Connected
    with api_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["event_type"] == "connected"
        factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]

        def fail_connect(_: httpx2.Request) -> httpx2.Response:
            raise httpx2.ConnectError("Connection refused")

        factory.set_transport_override("ollama", httpx2.MockTransport(fail_connect))
        test_resp = api_client.post("/api/v1/ai/providers/ollama/test-connection")
        assert test_resp.status_code == 200
        assert test_resp.json()["success"] is False
        assert test_resp.json()["status"] == "disconnected"

        event = ws.receive_json()
        assert event["event_type"] == "ai.provider_connection_failed"

    # Disabled provider rejects generation cleanly without fallback
    disable_resp = api_client.patch("/api/v1/ai/providers/ollama", json={"is_enabled": False})
    assert disable_resp.status_code == 200
    disabled_gen = api_client.post("/api/v1/ai/generate", json={"prompt": "Blocked"})
    assert disabled_gen.status_code == 403
    assert disabled_gen.json()["error"] == "PROVIDER_DISABLED"
