"""Phase 15.2.2 unit tests for Google Gemini adapter, model discovery, errors, streaming, and cancellation."""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest

from app.ai.configuration import (
    GEMINI_API_DOCS_URL,
    GEMINI_MAX_RESPONSE_BYTES,
    classify_gemini_model_tier,
    is_gemini_model_free_tier_verified,
    validate_gemini_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import AIChatMessage, AIGenerationRequest
from app.ai.provider_registry import build_default_ai_provider_registry
from app.ai.providers.gemini.provider import GeminiProvider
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
def test_gemini_registration_url_validation_and_tier_classification() -> None:
    registry = build_default_ai_provider_registry()
    meta = registry.get_metadata("gemini")
    assert meta.provider_id == "gemini"
    assert meta.provider_type == ProviderType.CLOUD
    assert meta.pricing_category == ProviderPricingCategory.FREE_CLOUD_LIMITED
    assert meta.requires_api_key is True
    assert meta.requires_payment_method is False
    assert meta.requires_billing_account is False
    assert GEMINI_API_DOCS_URL in (meta.documentation_url or "")

    assert (
        validate_gemini_base_url("https://generativelanguage.googleapis.com/v1beta/")
        == "https://generativelanguage.googleapis.com/v1beta"
    )
    assert validate_gemini_base_url("http://127.0.0.1:9999/v1beta") == "http://127.0.0.1:9999/v1beta"

    for bad_url in (
        "http://generativelanguage.googleapis.com/v1beta",
        "https://user:pass@generativelanguage.googleapis.com/v1beta",
        "https://generativelanguage.googleapis.com/v1beta?key=leak",
        "ftp://generativelanguage.googleapis.com/v1beta",
    ):
        with pytest.raises(DomainValidationError):
            validate_gemini_base_url(bad_url)

    # Current and established Free Tier models pass
    for free_id in (
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3-flash-preview",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
    ):
        assert classify_gemini_model_tier(free_id, ["generateContent"]) == "free_tier_eligible"
        assert is_gemini_model_free_tier_verified(free_id, ["generateContent"]) is True

    # Deprecated / non-generateContent models flagged unavailable
    assert classify_gemini_model_tier("gemini-1.5-flash", ["generateContent"]) == "deprecated_or_unavailable"
    assert classify_gemini_model_tier("gemini-2.5-flash", ["embedContent"]) == "deprecated_or_unavailable"
    assert (
        classify_gemini_model_tier(
            "gemini-2.0-flash",
            ["generateContent"],
            description="Deprecated model, discontinued.",
        )
        == "deprecated_or_unavailable"
    )

    # Paid / frontier / specialized media models strictly blocked
    for paid_id in (
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-3.1-pro-preview",
        "gemini-2.5-pro",
        "imagen-3.0-generate-002",
        "veo-2.0-generate-001",
    ):
        assert classify_gemini_model_tier(paid_id, ["generateContent"]) == "paid_or_excluded"
        assert is_gemini_model_free_tier_verified(paid_id, ["generateContent"]) is False


@pytest.mark.unit
@pytest.mark.anyio
async def test_gemini_paginated_discovery_dynamic_selection_streaming_json_and_params() -> None:
    secret_key = "AIzaUnitDiscoverySecretKey001122"
    observed: list[dict[str, object]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers.get("x-goog-api-key") == secret_key
        assert secret_key not in str(request.url)

        if request.url.path.endswith("/models"):
            page_token = request.url.params.get("pageToken")
            if not page_token:
                return httpx2.Response(
                    200,
                    json={
                        "models": [
                            {
                                "name": "models/gemini-3-flash-preview",
                                "displayName": "Gemini 3 Flash Preview",
                                "version": "001",
                                "inputTokenLimit": 1048576,
                                "outputTokenLimit": 65536,
                                "supportedGenerationMethods": ["generateContent", "countTokens"],
                            },
                            {
                                "name": "models/gemini-3.1-pro-preview",
                                "displayName": "Gemini 3.1 Pro Preview",
                                "supportedGenerationMethods": ["generateContent"],
                            },
                            {
                                "name": "models/gemini-1.5-flash",
                                "displayName": "Gemini 1.5 Flash",
                                "description": "Deprecated legacy model",
                                "supportedGenerationMethods": ["generateContent"],
                            },
                        ],
                        "nextPageToken": "page_2",
                    },
                )
            return httpx2.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-4-hydrogen",
                            "displayName": "Gemini 4 Hydrogen",
                            "inputTokenLimit": 1048576,
                            "outputTokenLimit": 32768,
                            "supportedGenerationMethods": ["generateContent"],
                        }
                    ]
                },
            )

        if request.url.path.endswith(":generateContent"):
            body = json.loads(request.content.decode("utf-8"))
            observed.append({"path": request.url.path, "body": body})
            return httpx2.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {"role": "model", "parts": [{"text": '{"answer": "verified"}'}]},
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 14,
                        "candidatesTokenCount": 5,
                        "totalTokenCount": 19,
                    },
                },
            )

        if request.url.path.endswith(":streamGenerateContent"):
            body = json.loads(request.content.decode("utf-8"))
            observed.append({"stream_path": request.url.path, "body": body})
            sse = (
                b'data: {"candidates":[{"content":{"parts":[{"text":"Gemini "}]}}]}\n\n'
                b'data: {"candidates":[{"content":{"parts":[{"text":"streamed"}]},"finishReason":"STOP"}],"usageMetadata":{"promptTokenCount":8,"candidatesTokenCount":3,"totalTokenCount":11}}\n\n'
            )
            return httpx2.Response(200, content=sse)

        return httpx2.Response(404)

    provider = GeminiProvider(
        api_key=secret_key,
        connect_timeout_seconds=7.0,
        timeout_seconds=45.0,
        default_temperature=0.35,
        default_max_tokens=512,
        transport=_mock_transport(handler),
    )

    conn = await provider.test_connection()
    assert conn.success is True
    assert conn.status == ProviderConnectionStatus.CONNECTED
    assert conn.available_models_count == 2  # Paid 3.1-pro and deprecated 1.5-flash excluded

    models = await provider.list_models()
    assert [m.id for m in models] == ["gemini-3-flash-preview", "gemini-4-hydrogen"]
    assert models[0].details["input_token_limit"] == 1048576
    assert models[0].details["output_token_limit"] == 65536
    assert models[0].details["supports_system_instruction"] is True

    # Dynamic resolution when no static model was preselected + history + system instruction + JSON schema
    json_res = await provider.generate(
        AIGenerationRequest(
            system_prompt="Return structured output.",
            messages=(
                AIChatMessage(role="user", content="Previous question"),
                AIChatMessage(role="assistant", content="Previous answer"),
            ),
            prompt="Confirm status",
            response_format="json",
            json_schema={"type": "OBJECT"},
        )
    )
    assert json_res.model == "gemini-3-flash-preview"
    assert json_res.structured_output == {"answer": "verified"}
    sent = observed[0]["body"]
    assert sent["systemInstruction"]["parts"][0]["text"] == "Return structured output."  # type: ignore[index]
    assert sent["contents"][0]["role"] == "user"  # type: ignore[index]
    assert sent["contents"][1]["role"] == "model"  # type: ignore[index]
    assert sent["generationConfig"]["temperature"] == 0.35  # type: ignore[index]
    assert sent["generationConfig"]["maxOutputTokens"] == 512  # type: ignore[index]
    assert sent["generationConfig"]["responseMimeType"] == "application/json"  # type: ignore[index]

    chunks = [c async for c in provider.generate_stream(AIGenerationRequest(prompt="Stream it", stream=True))]
    assert "".join(c.delta for c in chunks) == "Gemini streamed"
    assert chunks[-1].done is True
    assert chunks[-1].usage is not None
    assert chunks[-1].usage.total_tokens == 11


@pytest.mark.unit
@pytest.mark.anyio
async def test_gemini_error_taxonomy_safety_bounds_stream_interruption_and_cancel() -> None:
    secret_key = "AIzaErrorSecretDoNotLeak998877"

    # 1. HTTP 400 API_KEY_INVALID -> AUTHENTICATION_FAILED without key leak
    def invalid_key_400(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            400,
            json={
                "error": {
                    "status": "INVALID_ARGUMENT",
                    "message": f"API key not valid: {secret_key}",
                    "details": [{"reason": "API_KEY_INVALID"}],
                }
            },
        )

    p_bad_key = GeminiProvider(api_key=secret_key, selected_model="gemini-3-flash-preview", transport=_mock_transport(invalid_key_400))
    with pytest.raises(AIProviderError) as exc_key:
        await p_bad_key.generate(AIGenerationRequest(prompt="Hi"))
    assert exc_key.value.ai_error_code == AIErrorCode.AUTHENTICATION_FAILED
    assert secret_key not in exc_key.value.message

    # 2. HTTP 400 deprecated/unsupported model -> MODEL_NOT_AVAILABLE
    def deprecated_400(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            400,
            json={"error": {"status": "INVALID_ARGUMENT", "message": "Model is not supported for generateContent."}},
        )

    p_dep = GeminiProvider(api_key=secret_key, selected_model="gemini-2.0-flash", transport=_mock_transport(deprecated_400))
    with pytest.raises(AIProviderError) as exc_dep:
        await p_dep.generate(AIGenerationRequest(prompt="Hi"))
    assert exc_dep.value.ai_error_code == AIErrorCode.MODEL_NOT_AVAILABLE

    # 3. Safety block on candidate output -> MODEL_NOT_AVAILABLE
    def safety_block(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={"candidates": [{"content": {"parts": []}, "finishReason": "SAFETY"}]},
        )

    p_safety = GeminiProvider(api_key=secret_key, selected_model="gemini-3-flash-preview", transport=_mock_transport(safety_block))
    with pytest.raises(AIProviderError) as exc_safety:
        await p_safety.generate(AIGenerationRequest(prompt="Hi"))
    assert exc_safety.value.ai_error_code == AIErrorCode.MODEL_NOT_AVAILABLE
    assert "SAFETY" in exc_safety.value.message

    # 4. Oversized response payload -> INVALID_RESPONSE
    def oversized(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"x" * (GEMINI_MAX_RESPONSE_BYTES + 64))

    p_big = GeminiProvider(api_key=secret_key, selected_model="gemini-3-flash-preview", transport=_mock_transport(oversized))
    with pytest.raises(AIProviderError) as exc_big:
        await p_big.generate(AIGenerationRequest(prompt="Hi"))
    assert exc_big.value.ai_error_code == AIErrorCode.INVALID_RESPONSE

    # 5. ConnectTimeout & TransportError -> distinct timeout / connection errors
    def connect_to(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectTimeout("Connect timeout")

    p_cto = GeminiProvider(api_key=secret_key, connect_timeout_seconds=4.0, selected_model="gemini-3-flash-preview", transport=_mock_transport(connect_to))
    with pytest.raises(AIProviderError) as exc_cto:
        await p_cto.generate(AIGenerationRequest(prompt="Hi"))
    assert exc_cto.value.ai_error_code == AIErrorCode.REQUEST_TIMEOUT

    # 6. Mid-stream interruption -> CONNECTION_FAILED
    def broken_stream(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.RemoteProtocolError("stream reset")

    p_broken = GeminiProvider(api_key=secret_key, selected_model="gemini-3-flash-preview", transport=_mock_transport(broken_stream))
    with pytest.raises(AIProviderError) as exc_stream:
        async for _chunk in p_broken.generate_stream(AIGenerationRequest(prompt="Hi", stream=True)):
            pass
    assert exc_stream.value.ai_error_code == AIErrorCode.CONNECTION_FAILED

    # 7. Task cancellation propagates cleanly without leaking secrets
    class _SlowTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(5.0)
            return httpx2.Response(200, json={})

    p_slow = GeminiProvider(api_key=secret_key, selected_model="gemini-3-flash-preview", transport=_SlowTransport())
    task = asyncio.create_task(p_slow.generate(AIGenerationRequest(prompt="Slow request")))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
