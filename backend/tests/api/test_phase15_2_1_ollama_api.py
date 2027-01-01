"""Phase 15.2.1 API, pull-job, deletion, security, orchestration, and privacy tests for Ollama."""

from __future__ import annotations

import asyncio
import json
import time

import httpx2
import pytest
from fastapi.testclient import TestClient


@pytest.mark.api
def test_ollama_api_config_ssrf_connect_models_delete_disconnect_and_privacy(
    api_client: TestClient,
) -> None:
    # 1. Verify initial honest state & default loopback URL
    initial = api_client.get("/api/v1/ai/providers/ollama")
    assert initial.status_code == 200
    init_body = initial.json()
    assert init_body["provider_id"] == "ollama"
    assert init_body["connection_status"] == "unknown"
    assert init_body["configuration"]["base_url"] == "http://127.0.0.1:11434"
    assert init_body["connect_timeout_seconds"] == 10.0

    # 2. SSRF & unsafe endpoint URLs rejected with 422
    for bad_url in (
        "http://169.254.169.254/latest/meta-data",
        "http://192.168.1.40:11434",
        "https://remote-llm.example.com",
        "http://user:pass@127.0.0.1:11434",
    ):
        bad_patch = api_client.patch(
            "/api/v1/ai/providers/ollama",
            json={"base_url": bad_url},
        )
        assert bad_patch.status_code == 422

    # 3. Persist non-sensitive Ollama provider settings without new DB tables
    saved_cfg = api_client.patch(
        "/api/v1/ai/providers/ollama",
        json={
            "base_url": "http://127.0.0.1:11435",
            "connect_timeout_seconds": 6.0,
            "timeout_seconds": 42.0,
            "temperature": 0.4,
            "max_tokens": 1024,
            "stream_by_default": False,
        },
    )
    assert saved_cfg.status_code == 200
    cfg_json = saved_cfg.json()
    assert cfg_json["configuration"]["base_url"] == "http://127.0.0.1:11435"
    assert cfg_json["connect_timeout_seconds"] == 6.0
    assert cfg_json["timeout_seconds"] == 42.0
    assert cfg_json["temperature"] == 0.4
    assert cfg_json["max_tokens"] == 1024
    assert cfg_json["stream_by_default"] is False

    # Restore default mock endpoint URL before attaching MockTransport
    assert (
        api_client.patch(
            "/api/v1/ai/providers/ollama",
            json={"base_url": "http://127.0.0.1:11434"},
        ).status_code
        == 200
    )

    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    state = {
        "online": False,
        "models": [
            {
                "name": "llama3.2:1b",
                "size": 1_300_000_000,
                "details": {"family": "llama", "parameter_size": "1B", "quantization_level": "Q4_K_M"},
            },
            {
                "name": "qwen2.5:3b",
                "size": 2_000_000_000,
                "details": {"family": "qwen2", "parameter_size": "3B", "quantization_level": "Q4_0"},
            },
        ],
    }

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if not state["online"]:
            raise httpx2.ConnectError("Connection refused")
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": state["models"]})
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.3"})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            assert body["options"]["temperature"] == 0.4
            assert body["options"]["num_predict"] == 1024
            return httpx2.Response(
                200,
                json={
                    "model": str(body["model"]),
                    "message": {"role": "assistant", "content": "SECRET_RESPONSE_BODY_XYZ"},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 10,
                    "eval_count": 4,
                },
            )
        if request.url.path == "/api/delete" and request.method == "DELETE":
            target = str(json.loads(request.content.decode("utf-8"))["model"])
            before = len(state["models"])
            state["models"] = [m for m in state["models"] if m["name"] != target]
            if len(state["models"]) == before:
                return httpx2.Response(404, json={"error": f"model '{target}' not found"})
            return httpx2.Response(200, json={})
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))

    # 4. Connect fails honestly when daemon is offline (never faked)
    conn_offline = api_client.post("/api/v1/ai/providers/ollama/connect")
    assert conn_offline.status_code == 200
    assert conn_offline.json()["success"] is False
    assert conn_offline.json()["status"] == "disconnected"

    # 5. Also verify NO silent cloud fallback when Gemini key is configured
    def gemini_fail_if_called(_: httpx2.Request) -> httpx2.Response:
        raise AssertionError("Gemini must NEVER be called silently when Ollama is offline.")

    factory.set_transport_override("gemini", httpx2.MockTransport(gemini_fail_if_called))
    assert (
        api_client.patch(
            "/api/v1/ai/providers/gemini",
            json={"api_key": "AIzaTestNoSilentFallback123456"},
        ).status_code
        == 200
    )
    gen_offline = api_client.post(
        "/api/v1/ai/generate",
        json={"prompt": "Should fail locally", "model_id": "llama3.2:1b"},
    )
    assert gen_offline.status_code == 503
    assert gen_offline.json()["error"] == "CONNECTION_FAILED"

    # 6. Bring Ollama online, connect & verify model discovery + inference + privacy log check
    state["online"] = True
    conn_online = api_client.post("/api/v1/ai/providers/ollama/connect")
    assert conn_online.status_code == 200
    assert conn_online.json()["success"] is True
    assert conn_online.json()["status"] == "connected"
    assert conn_online.json()["available_models_count"] == 2

    status_after_conn = api_client.get("/api/v1/ai/providers/ollama").json()
    assert status_after_conn["selected_model"] == "llama3.2:1b"
    assert status_after_conn["selected_model_available"] is True
    assert status_after_conn["last_connected_at"] is not None

    secret_prompt = "PRIVATE_USER_PROMPT_TOKEN_ABC"
    gen_ok = api_client.post("/api/v1/ai/generate", json={"prompt": secret_prompt})
    assert gen_ok.status_code == 200
    assert gen_ok.json()["content"] == "SECRET_RESPONSE_BODY_XYZ"

    # Verify prompt and response content are NOT persisted to audit logs by default
    logs_resp = api_client.get("/api/v1/logs?limit=50")
    assert logs_resp.status_code == 200
    assert secret_prompt not in logs_resp.text
    assert "SECRET_RESPONSE_BODY_XYZ" not in logs_resp.text

    # 7. Detect unavailable selected model if removed externally
    state["models"] = [m for m in state["models"] if m["name"] != "llama3.2:1b"]
    models_res = api_client.get("/api/v1/ai/providers/ollama/models")
    assert models_res.status_code == 200
    assert models_res.json()["selected_model"] == "llama3.2:1b"
    assert models_res.json()["selected_model_available"] is False

    # Re-add llama3.2:1b, then test consent-gated delete clearing selected_model
    state["models"].append({"name": "llama3.2:1b", "size": 1_300_000_000, "details": {}})
    del_denied = api_client.delete("/api/v1/ai/providers/ollama/models?model=llama3.2:1b")
    assert del_denied.status_code == 422

    del_ok = api_client.post(
        "/api/v1/ai/providers/ollama/models/delete",
        json={"model": "llama3.2:1b", "confirm_delete": True},
    )
    assert del_ok.status_code == 200
    assert del_ok.json()["deleted"] is True

    after_del = api_client.get("/api/v1/ai/providers/ollama").json()
    assert after_del["selected_model"] is None

    # 8. Disconnect cleanly
    disc = api_client.post("/api/v1/ai/providers/ollama/disconnect")
    assert disc.status_code == 200
    assert disc.json()["connection_status"] == "disconnected"
    assert disc.json()["is_available"] is False


@pytest.mark.api
def test_ollama_tracked_download_progress_and_cancellation(api_client: TestClient) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    models_db = [{"name": "llama3.2:1b", "size": 1_300_000_000, "details": {}}]

    class _StreamPullTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/api/tags":
                return httpx2.Response(200, json={"models": models_db})
            if request.url.path == "/api/version":
                return httpx2.Response(200, json={"version": "0.6.3"})
            if request.url.path == "/api/pull":
                body = json.loads(request.content.decode("utf-8"))
                model_name = str(body["model"])
                if model_name == "slow:7b":
                    async def _slow_stream():
                        yield b'{"status":"pulling manifest"}\n'
                        yield b'{"status":"downloading","total":1000,"completed":100}\n'
                        await asyncio.sleep(5.0)
                        yield b'{"status":"success"}\n'

                    return httpx2.Response(200, stream=_slow_stream())

                models_db.append({"name": model_name, "size": 2_000_000_000, "details": {}})
                ndjson = (
                    b'{"status":"pulling manifest"}\n'
                    b'{"status":"downloading","digest":"sha256:1","total":1000,"completed":500}\n'
                    b'{"status":"verifying sha256 digest"}\n'
                    b'{"status":"success"}\n'
                )
                return httpx2.Response(200, content=ndjson)
            return httpx2.Response(404)

    factory.set_transport_override("ollama", _StreamPullTransport())

    denied = api_client.post(
        "/api/v1/ai/providers/ollama/models/pull/start",
        json={"model": "qwen2.5:1.5b", "confirm_download": False},
    )
    assert denied.status_code == 422

    started = api_client.post(
        "/api/v1/ai/providers/ollama/models/pull/start",
        json={"model": "qwen2.5:1.5b", "confirm_download": True},
    )
    assert started.status_code == 200
    pull_id = started.json()["pull_id"]

    deadline = time.monotonic() + 5.0
    job = started.json()
    while time.monotonic() < deadline and not job["completed"]:
        job = api_client.get(f"/api/v1/ai/providers/ollama/models/pull/{pull_id}").json()
        if job["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.05)
    assert job["completed"] is True
    assert job["percent"] == 100.0

    # Start slow pull and cancel safely
    slow_start = api_client.post(
        "/api/v1/ai/providers/ollama/models/pull/start",
        json={"model": "slow:7b", "confirm_download": True},
    )
    assert slow_start.status_code == 200
    slow_id = slow_start.json()["pull_id"]
    time.sleep(0.1)

    cancelled = api_client.post(f"/api/v1/ai/providers/ollama/models/pull/{slow_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["cancelled"] is True
    assert cancelled.json()["status"] == "cancelled"


@pytest.mark.api
def test_ollama_orchestrator_security_boundary_and_malformed_plan(
    api_client: TestClient,
) -> None:
    factory = api_client.app.state.ai_provider_manager.factory  # type: ignore[union-attr]
    mode = {"scenario": "valid_system_info"}

    def ollama_orch_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/tags":
            return httpx2.Response(
                200,
                json={"models": [{"name": "llama3.2:3b", "size": 2_000_000_000}]},
            )
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            sys_prompt = str(body["messages"][0]["content"]).lower()
            if "intent" in sys_prompt or "classify" in sys_prompt:
                reply = json.dumps(
                    {
                        "intent": "SYSTEM_INFORMATION",
                        "confidence": 0.94,
                        "entities": {},
                        "required_parameters": [],
                        "missing_parameters": [],
                        "requires_clarification": False,
                        "clarification_question": None,
                        "reasoning": "Inspect local host telemetry.",
                    }
                )
            elif mode["scenario"] == "malformed":
                reply = "{broken-json"
            elif mode["scenario"] == "unregistered_shell":
                reply = json.dumps(
                    {
                        "summary": "Attempt arbitrary shell command",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "HIGH",
                        "user_explanation": "Trying shell",
                        "steps": [
                            {
                                "step_id": "step_1",
                                "tool_name": "run_arbitrary_shell",
                                "description": "Execute powershell command",
                                "parameters": {"cmd": "whoami"},
                                "depends_on": [],
                            }
                        ],
                    }
                )
            else:
                reply = json.dumps(
                    {
                        "summary": "Read host system information",
                        "requires_clarification": False,
                        "clarification_question": None,
                        "collected_parameters": {},
                        "missing_parameters": [],
                        "estimated_complexity": "LOW",
                        "user_explanation": "I will gather system information safely.",
                        "steps": [
                            {
                                "step_id": "step_1",
                                "tool_name": "system_info",
                                "description": "Read host hardware/OS metrics",
                                "parameters": {},
                                "depends_on": [],
                            }
                        ],
                    }
                )
            return httpx2.Response(
                200,
                json={"model": "llama3.2:3b", "message": {"role": "assistant", "content": reply}, "done": True},
            )
        return httpx2.Response(404)

    factory.set_transport_override("ollama", httpx2.MockTransport(ollama_orch_handler))
    assert api_client.post("/api/v1/ai/providers/ollama/connect").json()["success"] is True

    # 1. Valid plan goes through PlanValidator + PolicyEngine + AutomationEngine
    chat_resp = api_client.post(
        "/api/v1/ai/chat",
        json={"message": "Check system CPU and memory info"},
    )
    assert chat_resp.status_code == 200
    plan = chat_resp.json()["plan"]
    assert plan["status"] == "validated"
    assert plan["steps"][0]["tool_name"] == "system_info"

    # Cannot execute unregistered/hallucinated shell tool
    mode["scenario"] = "unregistered_shell"
    bad_plan_resp = api_client.post(
        "/api/v1/ai/plan",
        json={"message": "Run powershell whoami"},
    )
    assert bad_plan_resp.status_code == 422
    assert bad_plan_resp.json()["error"] in {"UNKNOWN_TOOL", "PLAN_VALIDATION_FAILED"}
    assert "run_arbitrary_shell" in json.dumps(bad_plan_resp.json())

    # Malformed structured JSON fails safely with normalized error
    mode["scenario"] = "malformed"
    malformed_resp = api_client.post(
        "/api/v1/ai/plan",
        json={"message": "Inspect system"},
    )
    assert malformed_resp.status_code == 422
    assert malformed_resp.json()["error"] == "PLAN_GENERATION_FAILED"
