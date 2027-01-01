"""Phase 15.2.3 unit tests for Groq diagnostics, rate limits, retries, model filtering, and cancellation."""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest

from app.ai.configuration import is_groq_chat_model, validate_groq_base_url
from app.ai.exceptions import AIProviderError
from app.ai.models import AIChatMessage, AIGenerationRequest
from app.ai.provider_registry import build_default_ai_provider_registry
from app.ai.providers.groq.provider import GroqProvider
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
def test_groq_registration_url_validation_and_chat_model_filtering() -> None:
    registry = build_default_ai_provider_registry()
    meta = registry.get_metadata("groq")
    assert meta.provider_id == "groq"
    assert meta.provider_type == ProviderType.CLOUD
    assert meta.pricing_category == ProviderPricingCategory.FREE_CLOUD_LIMITED
    assert meta.requires_api_key is True
    assert meta.requires_payment_method is False

    assert validate_groq_base_url("https://api.groq.com/openai/v1/") == "https://api.groq.com/openai/v1"
    assert validate_groq_base_url("http://127.0.0.1:9000/openai/v1") == "http://127.0.0.1:9000/openai/v1"

    for bad_url in (
        "http://api.groq.com/openai/v1",
        "https://user:pass@api.groq.com/openai/v1",
        "https://api.groq.com/openai/v1?key=abc",
    ):
        with pytest.raises(DomainValidationError):
            validate_groq_base_url(bad_url)

    for chat_id in ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b", "allam-2-7b"):
        assert is_groq_chat_model(chat_id) is True

    for excluded_id in (
        "whisper-large-v3",
        "whisper-large-v3-turbo",
        "canopylabs/orpheus-v1-english",
        "playai-tts",
        "meta-llama/llama-prompt-guard-2-22m",
        "meta-llama/llama-prompt-guard-2-86m",
        "openai/gpt-oss-safeguard-20b",
    ):
        assert is_groq_chat_model(excluded_id) is False


@pytest.mark.unit
@pytest.mark.anyio
async def test_groq_discovery_transient_429_retry_after_and_generation_features() -> None:
    secret_key = "gsk_Phase1523UnitSecretToken001122"
    state = {"chat_attempts": 0}
    seen_bodies: list[dict[str, object]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers.get("authorization") == f"Bearer {secret_key}"

        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                headers={"x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": "99"},
                json={
                    "data": [
                        {"id": "allam-2-7b", "owned_by": "SDAIA", "context_window": 4096, "max_completion_tokens": 4096, "active": True},
                        {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072, "max_completion_tokens": 65536, "active": True},
                        {"id": "meta-llama/llama-prompt-guard-2-22m", "owned_by": "Meta", "context_window": 512, "active": True},
                        {"id": "whisper-large-v3", "owned_by": "OpenAI", "active": True},
                        {"id": "openai/gpt-oss-safeguard-20b", "owned_by": "OpenAI", "active": True},
                    ]
                },
            )

        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            seen_bodies.append(body)
            state["chat_attempts"] += 1
            if not body.get("stream") and state["chat_attempts"] == 1:
                return httpx2.Response(
                    429,
                    headers={
                        "retry-after": "0.05",
                        "x-ratelimit-limit-tokens": "8000",
                        "x-ratelimit-remaining-tokens": "0",
                        "x-ratelimit-reset-tokens": "50ms",
                    },
                    json={"error": {"message": f"Rate limit reached on tokens per minute (TPM) for key {secret_key}. Please try again in 50ms."}},
                )
            if body.get("stream"):
                sse = (
                    b'data: {"model":"openai/gpt-oss-20b","choices":[{"index":0,"delta":{"content":"Groq "}}]}\n\n'
                    b'data: {"model":"openai/gpt-oss-20b","choices":[{"index":0,"delta":{"content":"recovered!"},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":3,"total_tokens":13}}\n\n'
                    b"data: [DONE]\n\n"
                )
                return httpx2.Response(200, content=sse)
            return httpx2.Response(
                200,
                headers={"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "7850", "x-ratelimit-reset-tokens": "600ms"},
                json={
                    "model": str(body["model"]),
                    "choices": [{"message": {"content": '{"recovered": true}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
                },
            )
        return httpx2.Response(404)

    provider = GroqProvider(
        api_key=secret_key,
        connect_timeout_seconds=5.0,
        timeout_seconds=30.0,
        default_temperature=0.3,
        default_max_tokens=512,
        transport=_mock_transport(handler),
    )

    conn = await provider.test_connection()
    assert conn.success is True
    assert conn.available_models_count == 2  # prompt-guard, safeguard, whisper excluded

    models = await provider.list_models()
    assert [m.id for m in models] == ["openai/gpt-oss-20b", "allam-2-7b"]
    assert models[0].details["output_token_limit"] == 65536
    assert models[0].details["owned_by"] == "OpenAI"

    # Transient 429 retries transparently and applies conversation history, system prompt, temperature & max_tokens
    res = await provider.generate(
        AIGenerationRequest(
            system_prompt="System instruction",
            messages=(
                AIChatMessage(role="user", content="Prior prompt"),
                AIChatMessage(role="assistant", content="Prior reply"),
            ),
            prompt="Return summary",
            response_format="json",
        )
    )
    assert state["chat_attempts"] == 2
    assert res.model == "openai/gpt-oss-20b"
    assert res.structured_output == {"recovered": True}
    assert res.raw_metadata["rate_limit_details"]["remaining_tokens"] == "7850"
    assert seen_bodies[0]["temperature"] == 0.3
    assert seen_bodies[0]["max_tokens"] == 512

    chunks = [c async for c in provider.generate_stream(AIGenerationRequest(prompt="Hi", stream=True))]
    assert "".join(c.delta for c in chunks) == "Groq recovered!"
    assert chunks[-1].usage and chunks[-1].usage.total_tokens == 13


@pytest.mark.unit
@pytest.mark.anyio
async def test_groq_rate_limit_classification_no_daily_retry_reasoning_error_and_cancel() -> None:
    secret_key = "gsk_Phase1523ErrorSecretToken9988"

    # 1. Daily quota MUST NOT retry (calls == 1) and maps to FREE_QUOTA_EXHAUSTED
    daily_calls = {"n": 0}

    def daily_handler(_: httpx2.Request) -> httpx2.Response:
        daily_calls["n"] += 1
        return httpx2.Response(
            429,
            headers={"retry-after": "14400", "x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": "0"},
            json={"error": {"message": f"Rate limit reached on tokens per day (TPD) for {secret_key}."}},
        )

    p_daily = GroqProvider(api_key=secret_key, selected_model="openai/gpt-oss-20b", transport=_mock_transport(daily_handler))
    with pytest.raises(AIProviderError) as daily_exc:
        await p_daily.generate(AIGenerationRequest(prompt="Hi"))
    assert daily_calls["n"] == 1
    assert daily_exc.value.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED
    assert daily_exc.value.details and daily_exc.value.details["rate_limit_kind"] == "daily_quota"
    assert secret_key not in daily_exc.value.message

    # 2. Persistent 429 RPM with long retry-after > max_retry_wait fails immediately with cooldown details
    rpm_calls = {"n": 0}

    def rpm_handler(_: httpx2.Request) -> httpx2.Response:
        rpm_calls["n"] += 1
        return httpx2.Response(
            429,
            headers={"retry-after": "30", "x-ratelimit-limit-requests": "30", "x-ratelimit-remaining-requests": "0"},
            json={"error": {"message": "Too many requests per minute (RPM). Please try again in 30s."}},
        )

    p_rpm = GroqProvider(api_key=secret_key, selected_model="openai/gpt-oss-20b", transport=_mock_transport(rpm_handler))
    with pytest.raises(AIProviderError) as rpm_exc:
        await p_rpm.generate(AIGenerationRequest(prompt="Hi"))
    assert rpm_calls["n"] == 1
    assert rpm_exc.value.ai_error_code == AIErrorCode.RATE_LIMIT_EXCEEDED
    assert rpm_exc.value.details is not None
    assert rpm_exc.value.details["rate_limit_kind"] == "rpm"
    assert rpm_exc.value.details["retry_after_seconds"] == 30.0
    assert "cooldown_until" in rpm_exc.value.details

    # 3. 413 TPM payload-too-large never retries and gives prompt-sizing guidance
    p413_calls = {"n": 0}

    def tpm_413(_: httpx2.Request) -> httpx2.Response:
        p413_calls["n"] += 1
        return httpx2.Response(
            413,
            json={"error": {"message": "Request too large for model on TPM (tokens per minute)."}},
        )

    p_413 = GroqProvider(api_key=secret_key, selected_model="openai/gpt-oss-20b", transport=_mock_transport(tpm_413))
    with pytest.raises(AIProviderError) as exc_413:
        await p_413.generate(AIGenerationRequest(prompt="Huge"))
    assert p413_calls["n"] == 1
    assert exc_413.value.ai_error_code == AIErrorCode.RATE_LIMIT_EXCEEDED
    assert exc_413.value.details and exc_413.value.details["rate_limit_kind"] == "tpm"

    # 4. Reasoning-exhausted completion (empty content + reasoning + finish_reason=length) surfaces actionable message
    def reasoning_exhausted(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "model": "openai/gpt-oss-20b",
                "choices": [{"message": {"content": "", "reasoning": "Thinking..."}, "finish_reason": "length"}],
            },
        )

    p_reason = GroqProvider(api_key=secret_key, selected_model="openai/gpt-oss-20b", transport=_mock_transport(reasoning_exhausted))
    with pytest.raises(AIProviderError) as exc_reason:
        await p_reason.generate(AIGenerationRequest(prompt="Reply", max_tokens=16))
    assert exc_reason.value.ai_error_code == AIErrorCode.INVALID_RESPONSE
    assert "reasoning" in exc_reason.value.message.lower()

    # 5. Auth test_connection returns ERROR cleanly without claiming connected
    def bad_auth(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"error": {"message": f"Invalid API Key {secret_key}"}})

    conn_fail = await GroqProvider(api_key=secret_key, transport=_mock_transport(bad_auth)).test_connection()
    assert conn_fail.success is False
    assert conn_fail.status == ProviderConnectionStatus.ERROR
    assert secret_key not in conn_fail.message

    # 6. Request cancellation propagates cleanly
    class _SlowTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(5.0)
            return httpx2.Response(200, json={})

    task = asyncio.create_task(
        GroqProvider(api_key=secret_key, selected_model="openai/gpt-oss-20b", transport=_SlowTransport()).generate(
            AIGenerationRequest(prompt="Slow")
        )
    )
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
