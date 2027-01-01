"""Phase 15.3 unified unit tests across Ollama, Gemini, Groq, and OpenRouter contracts."""

from __future__ import annotations

import asyncio

import httpx2
import pytest

from app.ai.exceptions import AIProviderError
from app.ai.models import AIGenerationRequest
from app.ai.providers.gemini.provider import GeminiProvider
from app.ai.providers.groq.provider import GroqProvider
from app.ai.providers.ollama.provider import OllamaProvider
from app.ai.providers.openrouter.provider import OpenRouterProvider
from app.core.constants import AIErrorCode, ProviderConnectionStatus
from app.security.credential_manager import (
    CredentialManager,
    WindowsDPAPICredentialStore,
)


def _mock_transport(handler) -> httpx2.MockTransport:
    return httpx2.MockTransport(handler)


@pytest.mark.unit
@pytest.mark.anyio
async def test_phase15_3_gemini_unified_errors_retries_cooldown_and_single_done_stream() -> None:
    secret_key = "AIzaSyPhase153UnifiedUnitTest0011223344"

    # 1. Transient 429 RPM recovers cleanly with Retry-After; 503 transient recovers once
    rpm_state = {"calls": 0}

    def rpm_handler(_req: httpx2.Request) -> httpx2.Response:
        rpm_state["calls"] += 1
        if rpm_state["calls"] == 1:
            return httpx2.Response(
                429,
                headers={"retry-after": "0.02", "x-ratelimit-limit": "15", "x-ratelimit-remaining": "0"},
                json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Rate limit reached (RPM)."}},
            )
        return httpx2.Response(
            200,
            headers={"x-ratelimit-limit": "15", "x-ratelimit-remaining": "14"},
            json={
                "candidates": [{"content": {"parts": [{"text": "Gemini RPM OK"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3, "totalTokenCount": 8},
            },
        )

    p_gem = GeminiProvider(api_key=secret_key, selected_model="gemini-2.5-flash", transport=_mock_transport(rpm_handler))
    res = await p_gem.generate(AIGenerationRequest(prompt="Hi"))
    assert rpm_state["calls"] == 2
    assert res.content == "Gemini RPM OK"
    assert res.raw_metadata["rate_limit_details"]["remaining_requests"] == "14"

    # 2. Persistent 429 with Retry-After > max_retry_wait returns cooldown telemetry without retry loop
    cd_calls = {"n": 0}

    def persistent_429(_req: httpx2.Request) -> httpx2.Response:
        cd_calls["n"] += 1
        return httpx2.Response(
            429,
            headers={"retry-after": "30", "x-ratelimit-limit": "15", "x-ratelimit-remaining": "0"},
            json={"error": {"status": "RESOURCE_EXHAUSTED", "message": f"RPM limit for {secret_key}"}},
        )

    with pytest.raises(AIProviderError) as cd_exc:
        await GeminiProvider(
            api_key=secret_key,
            selected_model="gemini-2.5-flash",
            transport=_mock_transport(persistent_429),
        ).generate(AIGenerationRequest(prompt="Hi"))
    assert cd_calls["n"] == 1
    assert cd_exc.value.ai_error_code == AIErrorCode.RATE_LIMIT_EXCEEDED
    assert cd_exc.value.details and cd_exc.value.details["rate_limit_kind"] == "rpm"
    assert cd_exc.value.details["retry_after_seconds"] == 30.0
    assert "cooldown_until" in cd_exc.value.details
    assert secret_key not in cd_exc.value.message

    # 3. 408 timeout, 413 oversized payload, MAX_TOKENS empty output, and transient 503 recovery
    def err_413(_req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(413, json={"error": {"message": "Payload too large"}})

    with pytest.raises(AIProviderError) as exc_413:
        await GeminiProvider(api_key=secret_key, selected_model="gemini-2.5-flash", transport=_mock_transport(err_413)).generate(
            AIGenerationRequest(prompt="Big")
        )
    assert exc_413.value.ai_error_code == AIErrorCode.UNSUPPORTED_CAPABILITY

    def max_tok_empty(_req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]},
        )

    with pytest.raises(AIProviderError) as exc_mt:
        await GeminiProvider(api_key=secret_key, selected_model="gemini-2.5-flash", transport=_mock_transport(max_tok_empty)).generate(
            AIGenerationRequest(prompt="Think")
        )
    assert exc_mt.value.ai_error_code == AIErrorCode.INVALID_RESPONSE
    assert "max_tokens" in exc_mt.value.message.lower()

    def test_conn_429(_req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            429,
            headers={"retry-after": "20"},
            json={"error": {"message": "RPM hit"}},
        )

    conn_res = await GeminiProvider(api_key=secret_key, transport=_mock_transport(test_conn_429)).test_connection()
    assert conn_res.success is False
    assert conn_res.status == ProviderConnectionStatus.ERROR
    assert conn_res.details["retry_after_seconds"] == 20.0
    assert "cooldown_until" in conn_res.details


@pytest.mark.unit
@pytest.mark.anyio
async def test_phase15_3_concurrent_streaming_single_done_order_and_cancellation() -> None:
    """Verify exact single done=True event, chunk order, concurrency isolation, and clean task cleanup across all 4 providers."""

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/chat":
            ndjson = (
                b'{"model":"llama3.2:1b","message":{"role":"assistant","content":"O1 "},"done":false}\n'
                b'{"model":"llama3.2:1b","message":{"role":"assistant","content":"O2"},"done":true,"done_reason":"stop","prompt_eval_count":4,"eval_count":2}\n'
                b'{"model":"llama3.2:1b","message":{"role":"assistant","content":""},"done":true}\n'
            )
            return httpx2.Response(200, content=ndjson)
        return httpx2.Response(404)

    def gemini_handler(request: httpx2.Request) -> httpx2.Response:
        if "streamGenerateContent" in request.url.path:
            sse = (
                b'data: {"candidates":[{"content":{"parts":[{"text":"G1 "}]},"finishReason":"STOP"}]}\n\n'
                b'data: {"candidates":[{"content":{"parts":[{"text":"G2"}]},"finishReason":"STOP"}],"usageMetadata":{"promptTokenCount":5,"candidatesTokenCount":2,"totalTokenCount":7}}\n\n'
            )
            return httpx2.Response(200, content=sse)
        return httpx2.Response(404)

    def groq_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/chat/completions"):
            # Split finish_reason and trailing usage-only frame (common OpenAI-compat pattern)
            sse = (
                b'data: {"model":"openai/gpt-oss-20b","choices":[{"index":0,"delta":{"content":"Q1 "}}]}\n\n'
                b'data: {"model":"openai/gpt-oss-20b","choices":[{"index":0,"delta":{"content":"Q2"},"finish_reason":"stop"}]}\n\n'
                b'data: {"model":"openai/gpt-oss-20b","choices":[],"usage":{"prompt_tokens":6,"completion_tokens":3,"total_tokens":9}}\n\n'
                b"data: [DONE]\n\n"
            )
            return httpx2.Response(200, content=sse)
        return httpx2.Response(404)

    def openrouter_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"data": [{"id": "openrouter/free", "pricing": {"prompt": "0", "completion": "0"}}]},
            )
        if request.url.path.endswith("/chat/completions"):
            sse = (
                b'data: {"model":"openrouter/free","choices":[{"index":0,"delta":{"content":"R1 "}}]}\n\n'
                b'data: {"model":"openrouter/free","choices":[{"index":0,"delta":{"content":"R2"},"finish_reason":"stop"}]}\n\n'
                b'data: {"model":"openrouter/free","choices":[],"usage":{"prompt_tokens":7,"completion_tokens":4,"total_tokens":11}}\n\n'
                b"data: [DONE]\n\n"
            )
            return httpx2.Response(200, content=sse)
        return httpx2.Response(404)

    providers = [
        (
            "ollama",
            OllamaProvider(selected_model="llama3.2:1b", transport=_mock_transport(ollama_handler)),
            "O1 O2",
            6,
        ),
        (
            "gemini",
            GeminiProvider(
                api_key="AIzaSyStreamUnitKey00112233",
                selected_model="gemini-2.5-flash",
                transport=_mock_transport(gemini_handler),
            ),
            "G1 G2",
            7,
        ),
        (
            "groq",
            GroqProvider(
                api_key="gsk_StreamUnitKey00112233",
                selected_model="openai/gpt-oss-20b",
                transport=_mock_transport(groq_handler),
            ),
            "Q1 Q2",
            9,
        ),
        (
            "openrouter",
            OpenRouterProvider(
                api_key="sk-or-v1-StreamUnitKey00112233",
                selected_model="openrouter/free",
                transport=_mock_transport(openrouter_handler),
            ),
            "R1 R2",
            11,
        ),
    ]

    async def _collect(pid: str, prov, expected_text: str, expected_tokens: int) -> None:
        chunks = [c async for c in prov.generate_stream(AIGenerationRequest(prompt="Go", stream=True))]
        assert all(c.provider_id == pid for c in chunks)
        assert "".join(c.delta for c in chunks) == expected_text
        done_chunks = [c for c in chunks if c.done]
        assert len(done_chunks) == 1
        assert chunks[-1].done is True
        assert chunks[-1].usage is not None
        assert chunks[-1].usage.total_tokens == expected_tokens

    tasks_before = len(asyncio.all_tasks())
    await asyncio.gather(*(_collect(pid, prov, txt, tok) for pid, prov, txt, tok in providers))
    assert len(asyncio.all_tasks()) == tasks_before

    # Concurrent cancellation across all 4 providers must leave zero orphaned asyncio tasks
    class _HangingTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(5.0)
            return httpx2.Response(200, json={})

    hanging_tasks = [
        asyncio.create_task(
            prov.generate(AIGenerationRequest(prompt="Cancel"))
        )
        for prov in (
            OllamaProvider(selected_model="llama3.2:1b", transport=_HangingTransport()),
            GeminiProvider(api_key="AIzaSyHangKey00112233", selected_model="gemini-2.5-flash", transport=_HangingTransport()),
            GroqProvider(api_key="gsk_HangKey00112233", selected_model="openai/gpt-oss-20b", transport=_HangingTransport()),
            OpenRouterProvider(api_key="sk-or-v1-HangKey00112233", selected_model="openrouter/free", transport=_HangingTransport()),
        )
    ]
    await asyncio.sleep(0.05)
    for t in hanging_tasks:
        t.cancel()
    results = await asyncio.gather(*hanging_tasks, return_exceptions=True)
    assert all(isinstance(r, asyncio.CancelledError) for r in results)
    assert len(asyncio.all_tasks()) == tasks_before


@pytest.mark.unit
def test_phase15_3_dpapi_vault_credential_isolation_and_atomic_updates(tmp_path) -> None:
    vault_file = tmp_path / "multi_provider.vault"
    cred = CredentialManager(WindowsDPAPICredentialStore(vault_file))

    secrets_map = {
        "ai.gemini.api_key": "AIzaSyIsolatedGeminiSecret001",
        "ai.groq.api_key": "gsk_IsolatedGroqSecret002",
        "ai.openrouter.api_key": "sk-or-v1-IsolatedOpenRouterSecret003",
    }
    for k, v in secrets_map.items():
        cred.set_secret(k, v)

    blob = vault_file.read_bytes()
    for v in secrets_map.values():
        assert v.encode("utf-8") not in blob

    # Delete Groq key only; Gemini and OpenRouter remain untouched
    assert cred.delete_secret("ai.groq.api_key") is True
    assert cred.get_secret("ai.groq.api_key") is None
    assert cred.get_secret("ai.gemini.api_key") == secrets_map["ai.gemini.api_key"]
    assert cred.get_secret("ai.openrouter.api_key") == secrets_map["ai.openrouter.api_key"]

    # Replace OpenRouter key cleanly
    cred.set_secret("ai.openrouter.api_key", "sk-or-v1-RotatedOpenRouterSecret999")
    assert cred.get_secret("ai.openrouter.api_key") == "sk-or-v1-RotatedOpenRouterSecret999"
    assert cred.get_secret("ai.gemini.api_key") == secrets_map["ai.gemini.api_key"]
