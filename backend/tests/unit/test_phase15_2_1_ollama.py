"""Comprehensive Phase 15.2.1 unit tests for local Ollama adapter, SSRF, model lifecycle, and errors."""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest

from app.ai.configuration import (
    OLLAMA_DEFAULT_BASE_URL,
    OLLAMA_MAX_RESPONSE_BYTES,
    OLLAMA_WINDOWS_DOWNLOAD_URL,
    validate_ollama_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import AIChatMessage, AIGenerationRequest
from app.ai.provider_registry import build_default_ai_provider_registry
from app.ai.providers.ollama import client as ollama_client_mod
from app.ai.providers.ollama.provider import OllamaProvider
from app.core.constants import (
    AIErrorCode,
    ProviderConnectionStatus,
    ProviderPricingCategory,
    ProviderType,
)
from app.core.exceptions import DomainValidationError


def _mock_transport(handler) -> httpx2.MockTransport:
    return httpx2.MockTransport(handler)


@pytest.mark.unit
def test_ollama_registration_and_ssrf_endpoint_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = build_default_ai_provider_registry()
    meta = registry.get_metadata("ollama")
    assert meta.provider_id == "ollama"
    assert meta.provider_type == ProviderType.LOCAL
    assert meta.pricing_category == ProviderPricingCategory.FREE_LOCAL
    assert meta.requires_api_key is False
    assert meta.requires_payment_method is False
    assert meta.requires_billing_account is False
    assert OLLAMA_DEFAULT_BASE_URL == "http://127.0.0.1:11434"

    # Valid loopback URLs
    assert validate_ollama_base_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert validate_ollama_base_url("http://127.0.0.1:11435") == "http://127.0.0.1:11435"
    assert validate_ollama_base_url("http://[::1]:11434") == "http://[::1]:11434"
    assert validate_ollama_base_url("http://localhost:11434") == "http://localhost:11434"

    # Rejected SSRF, protocol, embedded credentials, path/query/fragment, and private/metadata targets
    bad_urls = [
        "ftp://127.0.0.1:11434",
        "http://user:pass@127.0.0.1:11434",
        "http://127.0.0.1:11434/api/chat?x=1",
        "http://127.0.0.1:11434#fragment",
        "http://127.0.0.1:11434/extra",
        "http://169.254.169.254/latest/meta-data",
        "http://169.254.169.254:11434",
        "http://0.0.0.0:11434",
        "http://192.168.1.25:11434",
        "http://10.0.0.5:11434",
        "http://[::ffff:169.254.169.254]:11434",
        "https://evil.example.com",
        "http://printer.local:11434",
        "http://service.internal:11434",
    ]
    for raw in bad_urls:
        with pytest.raises(DomainValidationError):
            validate_ollama_base_url(raw)

    # Reject DNS rebinding where localhost resolves to a non-loopback address
    from app.ai import configuration as ai_cfg

    monkeypatch.setattr(
        ai_cfg.socket,
        "getaddrinfo",
        lambda *_a, **_kw: [(2, 1, 6, "", ("10.10.0.5", 11434))],
    )
    with pytest.raises(DomainValidationError, match="non-loopback"):
        validate_ollama_base_url("http://localhost:11434")


@pytest.mark.unit
@pytest.mark.anyio
async def test_ollama_installation_vs_not_running_and_empty_inventory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unreachable(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused")

    # 1. Binary absent
    monkeypatch.setattr(
        ollama_client_mod,
        "detect_ollama_installation",
        lambda: (False, None),
    )
    p1 = OllamaProvider(selected_model="llama3.2:1b", transport=_mock_transport(unreachable))
    conn1 = await p1.test_connection()
    assert conn1.success is False
    assert conn1.status == ProviderConnectionStatus.DISCONNECTED
    assert OLLAMA_WINDOWS_DOWNLOAD_URL in conn1.message
    assert conn1.details["ollama_installed"] is False

    # 2. Binary present, service stopped
    monkeypatch.setattr(
        ollama_client_mod,
        "detect_ollama_installation",
        lambda: (True, "C:/Users/demo/AppData/Local/Programs/Ollama/ollama.exe"),
    )
    p2 = OllamaProvider(selected_model="llama3.2:1b", transport=_mock_transport(unreachable))
    conn2 = await p2.test_connection()
    assert conn2.success is False
    assert "ollama serve" in conn2.message
    assert conn2.details["ollama_installed"] is True

    # 3. Connected daemon with zero models installed
    def empty_daemon(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": []})
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.2"})
        return httpx2.Response(404)

    p3 = OllamaProvider(transport=_mock_transport(empty_daemon))
    conn3 = await p3.test_connection()
    assert conn3.success is True
    assert conn3.available_models_count == 0
    assert "no local models" in conn3.message.lower()
    assert await p3.list_models() == []


@pytest.mark.unit
@pytest.mark.anyio
async def test_ollama_pull_progress_cancel_and_explicit_delete() -> None:
    deleted_models: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/pull":
            ndjson = (
                b'{"status":"pulling manifest"}\n'
                b'{"status":"downloading","digest":"sha256:abc","total":1000,"completed":250}\n'
                b'{"status":"downloading","digest":"sha256:abc","total":1000,"completed":750}\n'
                b'{"status":"verifying sha256 digest"}\n'
                b'{"status":"success"}\n'
            )
            return httpx2.Response(200, content=ndjson)
        if request.url.path == "/api/delete" and request.method == "DELETE":
            body = json.loads(request.content.decode("utf-8"))
            target = str(body["model"])
            if target == "missing:1b":
                return httpx2.Response(404, json={"error": "model 'missing:1b' not found"})
            deleted_models.append(target)
            return httpx2.Response(200, json={})
        return httpx2.Response(404)

    provider = OllamaProvider(transport=_mock_transport(handler))

    # Pull streaming progress requires confirmation
    with pytest.raises(AIProviderError) as denied:
        async for _ in provider.pull_model_stream("llama3.2:1b", confirm_download=False):
            pass
    assert denied.value.ai_error_code == AIErrorCode.UNSUPPORTED_CAPABILITY

    frames = [
        frame
        async for frame in provider.pull_model_stream("llama3.2:1b", confirm_download=True)
    ]
    assert len(frames) == 5
    assert frames[1].percent == 25.0
    assert frames[2].percent == 75.0
    assert frames[-1].done is True
    assert frames[-1].percent == 100.0
    assert frames[-1].cancelled is False

    # Safe cancellation aborts cleanly
    cancel_evt = asyncio.Event()
    cancel_evt.set()
    cancelled_frames = [
        frame
        async for frame in provider.pull_model_stream(
            "llama3.2:1b",
            confirm_download=True,
            cancel_event=cancel_evt,
        )
    ]
    assert len(cancelled_frames) == 1
    assert cancelled_frames[0].cancelled is True
    assert cancelled_frames[0].status == "cancelled"

    # Explicit confirmation required for delete
    with pytest.raises(AIProviderError) as del_denied:
        await provider.delete_model("llama3.2:1b", confirm_delete=False)
    assert del_denied.value.ai_error_code == AIErrorCode.UNSUPPORTED_CAPABILITY

    with pytest.raises(AIProviderError) as del_missing:
        await provider.delete_model("missing:1b", confirm_delete=True)
    assert del_missing.value.ai_error_code == AIErrorCode.MODEL_NOT_FOUND

    deleted = await provider.delete_model("llama3.2:1b", confirm_delete=True)
    assert deleted.deleted is True
    assert deleted_models == ["llama3.2:1b"]


@pytest.mark.unit
@pytest.mark.anyio
async def test_ollama_inference_options_errors_limits_and_cancellation() -> None:
    captured_payloads: list[dict[str, object]] = []
    mode = {"case": "ok"}

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path != "/api/chat":
            return httpx2.Response(404)
        payload = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(payload)

        case = mode["case"]
        if case == "oom":
            return httpx2.Response(
                500,
                json={"error": "model requires more system memory (6.4 GiB) than is available"},
            )
        if case == "oversized":
            return httpx2.Response(200, content=b"x" * (OLLAMA_MAX_RESPONSE_BYTES + 64))
        if case == "bad_structured":
            return httpx2.Response(
                200,
                json={"model": "llama3.2:3b", "message": {"role": "assistant", "content": "{not-valid-json"}, "done": True},
            )
        if case == "midstream_drop":
            raise httpx2.RemoteProtocolError("daemon stopped mid-stream")
        if case == "http_503":
            return httpx2.Response(503, json={"error": "daemon reloading"})
        return httpx2.Response(
            200,
            json={
                "model": "llama3.2:3b",
                "message": {"role": "assistant", "content": "History acknowledged."},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 20,
                "eval_count": 5,
            },
        )

    provider = OllamaProvider(
        selected_model="llama3.2:3b",
        connect_timeout_seconds=7.0,
        timeout_seconds=45.0,
        default_temperature=0.3,
        default_max_tokens=512,
        transport=_mock_transport(handler),
    )

    # Conversation history + system instructions + default temperature/num_predict options
    res = await provider.generate(
        AIGenerationRequest(
            system_prompt="Be concise.",
            messages=(
                AIChatMessage(role="user", content="Prior question"),
                AIChatMessage(role="assistant", content="Prior answer"),
            ),
            prompt="Follow up",
        )
    )
    assert res.content == "History acknowledged."
    sent = captured_payloads[-1]
    assert [m["role"] for m in sent["messages"]] == ["system", "user", "assistant", "user"]  # type: ignore[index]
    assert sent["options"] == {"temperature": 0.3, "num_predict": 512}

    # Insufficient memory mapped cleanly
    mode["case"] = "oom"
    with pytest.raises(AIProviderError) as oom_exc:
        await provider.generate(AIGenerationRequest(prompt="Hi"))
    assert oom_exc.value.ai_error_code == AIErrorCode.MODEL_NOT_AVAILABLE
    assert "system memory" in oom_exc.value.message.lower()

    # Oversized response blocked
    mode["case"] = "oversized"
    with pytest.raises(AIProviderError) as size_exc:
        await provider.generate(AIGenerationRequest(prompt="Hi"))
    assert size_exc.value.ai_error_code == AIErrorCode.INVALID_RESPONSE

    # Malformed JSON response
    mode["case"] = "bad_structured"
    with pytest.raises(AIProviderError) as json_exc:
        await provider.generate(AIGenerationRequest(prompt="Hi", response_format="json"))
    assert json_exc.value.ai_error_code == AIErrorCode.INVALID_RESPONSE

    # Mid-stream service drop
    mode["case"] = "midstream_drop"
    with pytest.raises(AIProviderError) as drop_exc:
        async for _ in provider.generate_stream(AIGenerationRequest(prompt="Hi", stream=True)):
            pass
    assert drop_exc.value.ai_error_code == AIErrorCode.CONNECTION_FAILED
    assert "stopped or disconnected" in drop_exc.value.message.lower()

    # Unexpected 503 response
    mode["case"] = "http_503"
    with pytest.raises(AIProviderError) as srv_exc:
        await provider.generate(AIGenerationRequest(prompt="Hi"))
    assert srv_exc.value.ai_error_code == AIErrorCode.PROVIDER_UNAVAILABLE

    # Slow stream interrupted via task cancellation propagates CancelledError cleanly
    class _SlowAsyncTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(5.0)
            return httpx2.Response(200, json={})

    slow_provider = OllamaProvider(
        selected_model="llama3.2:3b",
        transport=_SlowAsyncTransport(),
    )
    task = asyncio.create_task(slow_provider.generate(AIGenerationRequest(prompt="Slow")))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
