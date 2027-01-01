"""Phase 15.2.4 unit tests for OpenRouter integration, free-model pricing gates, retries, and capabilities."""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest

from app.ai.configuration import (
    assert_safe_provider_configuration,
    classify_openrouter_model_pricing,
    is_openrouter_model_free_tier_verified,
    validate_openrouter_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import AIChatMessage, AIGenerationRequest
from app.ai.provider_registry import build_default_ai_provider_registry
from app.ai.providers.openrouter.provider import OpenRouterProvider
from app.core.constants import (
    AIErrorCode,
    ProviderConnectionStatus,
    ProviderPricingCategory,
    ProviderType,
)
from app.core.exceptions import DomainValidationError
from app.security.credential_manager import (
    CredentialManager,
    WindowsDPAPICredentialStore,
)


def _mock_transport(handler) -> httpx2.MockTransport:
    return httpx2.MockTransport(handler)


@pytest.mark.unit
def test_openrouter_registration_urls_headers_pricing_and_dpapi_vault(tmp_path) -> None:
    registry = build_default_ai_provider_registry()
    meta = registry.get_metadata("openrouter")
    assert meta.provider_id == "openrouter"
    assert meta.provider_type == ProviderType.CLOUD
    assert meta.pricing_category == ProviderPricingCategory.FREE_CLOUD_LIMITED
    assert meta.requires_api_key is True
    assert meta.requires_payment_method is False

    # HTTPS URL enforcement (with loopback HTTP allowed for local test harnesses)
    assert validate_openrouter_base_url("https://openrouter.ai/api/v1/") == "https://openrouter.ai/api/v1"
    assert validate_openrouter_base_url("http://127.0.0.1:9001/api/v1") == "http://127.0.0.1:9001/api/v1"
    for bad_url in (
        "http://openrouter.ai/api/v1",
        "https://user:pass@openrouter.ai/api/v1",
        "https://openrouter.ai/api/v1?key=abc",
    ):
        with pytest.raises(DomainValidationError):
            validate_openrouter_base_url(bad_url)

    # Custom attribution / header injection blocked cleanly
    for bad_cfg in (
        {"HTTP-Referer": "https://evil.example"},
        {"x_openrouter_title": "Spoof"},
        {"headers": {"X-Custom": "1"}},
        {"api_key": "sk-or-v1-NotAllowedInConfig"},
    ):
        with pytest.raises(DomainValidationError):
            assert_safe_provider_configuration(bad_cfg)

    # Strict pricing classification: never trust ':free' or 'free' in model name/ID alone
    assert classify_openrouter_model_pricing("meta-llama/llama-3.3-70b-instruct:free", {"prompt": "0", "completion": "0"})[0] == "free_verified"
    assert classify_openrouter_model_pricing("promo/zero-dollar-model", {"prompt": "0", "completion": "0", "request": "0"})[0] == "free_verified"
    assert classify_openrouter_model_pricing("fake/free-missing-pricing:free", None)[0] == "pricing_unavailable"
    assert classify_openrouter_model_pricing("fake/free-empty-dict:free", {})[0] == "pricing_unavailable"
    assert classify_openrouter_model_pricing("fake/free-partial:free", {"prompt": "0"})[0] == "pricing_unavailable"
    assert classify_openrouter_model_pricing("fake/free-null-comp:free", {"prompt": "0", "completion": None})[0] == "pricing_unavailable"
    assert classify_openrouter_model_pricing("fake/free-ambiguous:free", {"prompt": "0", "completion": "varies"})[0] == "pricing_unavailable"
    assert classify_openrouter_model_pricing("openrouter/auto", {"prompt": "-1", "completion": "-1"})[0] == "pricing_unavailable"
    assert classify_openrouter_model_pricing("sneaky/free-token-charge:free", {"prompt": "0.0001", "completion": "0"})[0] == "paid"
    assert classify_openrouter_model_pricing("sneaky/free-req-charge:free", {"prompt": "0", "completion": "0", "request": "0.01"})[0] == "paid"
    assert classify_openrouter_model_pricing("sneaky/free-image-charge:free", {"prompt": "0", "completion": "0", "image": "0.002"})[0] == "paid"

    assert is_openrouter_model_free_tier_verified("fake/claimed:free") is False
    assert is_openrouter_model_free_tier_verified("openrouter/free") is True
    assert is_openrouter_model_free_tier_verified("openrouter/free", {"prompt": "0.001", "completion": "0"}) is False

    # Encrypted DPAPI vault persistence
    vault_file = tmp_path / "openrouter.vault"
    cred_mgr = CredentialManager(WindowsDPAPICredentialStore(vault_file))
    secret = "sk-or-v1-Phase1524VaultTestSecret001122"
    cred_mgr.set_secret("ai.openrouter.api_key", secret)
    assert cred_mgr.get_secret("ai.openrouter.api_key") == secret
    assert secret.encode("utf-8") not in vault_file.read_bytes()


@pytest.mark.unit
@pytest.mark.anyio
async def test_openrouter_discovery_headers_pricing_gates_and_capabilities() -> None:
    secret_key = "sk-or-v1-Phase1524UnitDiscovery00112233"
    captured_requests: list[tuple[str, dict[str, str], dict[str, object] | None]] = []
    attempt_counter = {"n": 0}

    catalog_payload = {
        "data": [
            {
                "id": "openrouter/free",
                "name": "OpenRouter: Free Models Router",
                "context_length": 131072,
                "pricing": {"prompt": "0", "completion": "0"},
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "supported_parameters": ["temperature", "max_tokens", "response_format"],
                "top_provider": {"context_length": 131072, "max_completion_tokens": 8192},
                "active": True,
            },
            {
                "id": "qwen/qwen3-coder:free",
                "name": "Qwen: Qwen3 Coder (free)",
                "context_length": 262144,
                "pricing": {"prompt": "0", "completion": "0", "request": "0"},
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "supported_parameters": ["tools", "tool_choice", "temperature", "max_tokens"],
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
                "id": "claimed/free-without-pricing:free",
                "name": "Unverified Free Claim",
                "context_length": 32768,
                "pricing": None,
                "active": True,
            },
            {
                "id": "dynamic/auto:free",
                "name": "Dynamic Sentinel Router",
                "pricing": {"prompt": "-1", "completion": "-1"},
                "active": True,
            },
            {
                "id": "offline/free-model:free",
                "name": "Offline Free Model",
                "pricing": {"prompt": "0", "completion": "0"},
                "active": False,
            },
        ]
    }

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers.get("authorization") == f"Bearer {secret_key}"
        assert request.headers.get("http-referer") == "https://github.com/ayanvanani07/personal-automation-bot"
        assert request.headers.get("x-openrouter-title") == "Personal Automation Bot"
        assert request.headers.get("x-title") == "Personal Automation Bot"

        body = json.loads(request.content.decode("utf-8")) if request.content else None
        captured_requests.append((request.url.path, dict(request.headers), body))

        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                headers={"x-ratelimit-limit": "20", "x-ratelimit-remaining": "19"},
                json=catalog_payload,
            )

        if request.url.path.endswith("/chat/completions"):
            assert body is not None
            attempt_counter["n"] += 1
            if body.get("stream"):
                sse = (
                    b'data: {"model":"qwen/qwen3-coder:free","choices":[{"index":0,"delta":{"content":"Chunk 1 "}}]}\n\n'
                    b'data: {"model":"qwen/qwen3-coder:free","choices":[{"index":0,"delta":{"content":"Chunk 2"},"finish_reason":"stop"}],"usage":{"prompt_tokens":12,"completion_tokens":4,"total_tokens":16}}\n\n'
                    b"data: [DONE]\n\n"
                )
                return httpx2.Response(200, content=sse)

            # Assert qwen/qwen3-coder:free unsupported 'response_format' omitted cleanly & max_tokens clamped to 4096
            if body["model"] == "qwen/qwen3-coder:free":
                assert "response_format" not in body
                assert body.get("max_tokens") == 4096
                return httpx2.Response(
                    200,
                    json={
                        "model": "qwen/qwen3-coder:free",
                        "choices": [{"message": {"content": '{"status": "adapted_ok"}'}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 11, "completion_tokens": 5, "total_tokens": 16},
                    },
                )
            return httpx2.Response(
                200,
                json={
                    "model": str(body["model"]),
                    "choices": [{"message": {"content": "Paid model response"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 8, "completion_tokens": 4, "total_tokens": 12},
                },
            )
        return httpx2.Response(404)

    provider = OpenRouterProvider(
        api_key=secret_key,
        connect_timeout_seconds=12.0,
        timeout_seconds=45.0,
        default_temperature=0.25,
        default_max_tokens=8192,
        free_models_only=True,
        transport=_mock_transport(handler),
    )

    selectable, all_models, stats = await provider.list_catalog()
    assert [m.id for m in selectable] == ["openrouter/free", "qwen/qwen3-coder:free"]
    assert stats == {
        "total_count": 6,
        "free_count": 2,
        "paid_count": 1,
        "unverified_count": 2,
        "unavailable_count": 1,
    }

    by_id = {m.id: m for m in all_models}
    assert by_id["qwen/qwen3-coder:free"].details["owned_by"] == "qwen"
    assert by_id["qwen/qwen3-coder:free"].details["supports_tool_calling"] is True
    assert by_id["qwen/qwen3-coder:free"].supports_structured_output is False
    assert by_id["openai/gpt-4o"].details["input_modalities"] == ["text", "image"]
    assert by_id["openai/gpt-4o"].details["is_selectable"] is False
    assert by_id["claimed/free-without-pricing:free"].is_free_tier_verified is False
    assert by_id["claimed/free-without-pricing:free"].details["pricing_status"] == "pricing_unavailable"
    assert by_id["dynamic/auto:free"].details["pricing_status"] == "pricing_unavailable"
    assert by_id["offline/free-model:free"].details["is_available"] is False

    # 1. Parameter adaptation without switching selected model (qwen lacks response_format and caps max_tokens at 4096)
    adapted_res = await provider.generate(
        AIGenerationRequest(
            system_prompt="Assistant context",
            messages=(AIChatMessage(role="user", content="Previous turn"),),
            prompt="Provide JSON summary",
            model="qwen/qwen3-coder:free",
            response_format="json",
            max_tokens=16384,
        )
    )
    assert adapted_res.model == "qwen/qwen3-coder:free"
    assert adapted_res.structured_output == {"status": "adapted_ok"}
    assert "response_format" in adapted_res.raw_metadata["omitted_parameters"]
    assert adapted_res.raw_metadata["clamped_parameters"] == {"max_tokens": 4096}

    # 2. Streaming verification
    chunks = [
        c
        async for c in provider.generate_stream(
            AIGenerationRequest(prompt="Stream test", model="qwen/qwen3-coder:free", stream=True)
        )
    ]
    assert "".join(c.delta for c in chunks) == "Chunk 1 Chunk 2"
    assert chunks[-1].usage and chunks[-1].usage.total_tokens == 16

    # 3. Free-only mode blocks paid, unverified-pricing (:free), and unavailable models BEFORE /chat/completions
    before_calls = attempt_counter["n"]
    for blocked_model in ("openai/gpt-4o", "claimed/free-without-pricing:free", "dynamic/auto:free"):
        with pytest.raises(AIProviderError) as blocked_exc:
            await provider.generate(AIGenerationRequest(prompt="Test", model=blocked_model))
        assert blocked_exc.value.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED
    assert attempt_counter["n"] == before_calls

    with pytest.raises(AIProviderError) as unavail_exc:
        await provider.generate(AIGenerationRequest(prompt="Test", model="offline/free-model:free"))
    assert unavail_exc.value.ai_error_code == AIErrorCode.MODEL_NOT_FOUND
    assert attempt_counter["n"] == before_calls

    # 4. Pre-generation revalidation when fresh client has no prior /models load still catches missing/paid ':free'
    cold_provider = OpenRouterProvider(
        api_key=secret_key,
        free_models_only=True,
        transport=_mock_transport(handler),
    )
    with pytest.raises(AIProviderError) as cold_blocked:
        await cold_provider.generate(
            AIGenerationRequest(prompt="Test", model="claimed/free-without-pricing:free")
        )
    assert cold_blocked.value.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED

    # 5. Explicitly confirmed paid mode unlocks verified priced models while STILL blocking missing/unverified pricing
    paid_enabled_provider = OpenRouterProvider(
        api_key=secret_key,
        free_models_only=False,
        transport=_mock_transport(handler),
    )
    paid_res = await paid_enabled_provider.generate(
        AIGenerationRequest(prompt="Paid permitted", model="openai/gpt-4o")
    )
    assert paid_res.model == "openai/gpt-4o"
    assert paid_res.content == "Paid model response"

    with pytest.raises(AIProviderError) as unverified_even_paid:
        await paid_enabled_provider.generate(
            AIGenerationRequest(prompt="Unverified", model="claimed/free-without-pricing:free")
        )
    assert unverified_even_paid.value.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED


@pytest.mark.unit
@pytest.mark.anyio
async def test_openrouter_errors_retries_reactive_unsupported_param_and_cancellation() -> None:
    secret_key = "sk-or-v1-Phase1524RetryErrorSecret9988"

    # Reactive unsupported parameter recovery without switching model
    react_state = {"calls": 0}

    def react_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"data": [{"id": "openrouter/free", "pricing": {"prompt": "0", "completion": "0"}}]},
            )
        body = json.loads(request.content.decode("utf-8"))
        react_state["calls"] += 1
        if react_state["calls"] == 1:
            assert "temperature" in body
            return httpx2.Response(
                400,
                json={"error": {"message": "Value error, 'temperature' parameter is not supported by this model."}},
            )
        assert "temperature" not in body
        assert body["model"] == "openrouter/free"
        return httpx2.Response(
            200,
            json={"model": "openrouter/free", "choices": [{"message": {"content": "Recovered"}, "finish_reason": "stop"}]},
        )

    p_react = OpenRouterProvider(
        api_key=secret_key,
        selected_model="openrouter/free",
        transport=_mock_transport(react_handler),
    )
    react_res = await p_react.generate(AIGenerationRequest(prompt="Hi", temperature=0.7))
    assert react_state["calls"] == 2
    assert react_res.content == "Recovered"
    assert react_res.model == "openrouter/free"
    assert "temperature" in react_res.raw_metadata["omitted_parameters"]

    # Non-retryable permanent errors (401 auth, 402 credits, 403 spend, 404 missing, 413 oversized, 429 daily) -> 1 attempt only
    for status_code, payload_json, expected_code in (
        (401, {"error": {"message": f"Invalid auth token {secret_key}"}}, AIErrorCode.AUTHENTICATION_FAILED),
        (402, {"error": {"message": "Insufficient credits"}}, AIErrorCode.PAID_PROVIDER_BLOCKED),
        (403, {"error": {"message": "Key exceeded monthly spend limit"}}, AIErrorCode.PAID_PROVIDER_BLOCKED),
        (403, {"error": {"message": "Access restricted by key permissions"}}, AIErrorCode.AUTHENTICATION_FAILED),
        (404, {"error": {"message": "No endpoints found for model"}}, AIErrorCode.MODEL_NOT_FOUND),
        (413, {"error": {"message": "Request body too large"}}, AIErrorCode.UNSUPPORTED_CAPABILITY),
        (
            429,
            {"error": {"message": "Rate limit exceeded: free-models-per-day quota exhausted.", "metadata": {"limit_source": "free_tier"}}},
            AIErrorCode.FREE_QUOTA_EXHAUSTED,
        ),
    ):
        call_count = {"n": 0}

        def single_attempt_handler(
            _req: httpx2.Request,
            sc: int = status_code,
            pj: dict[str, object] = payload_json,
            cc: dict[str, int] = call_count,
        ) -> httpx2.Response:
            cc["n"] += 1
            return httpx2.Response(sc, json=pj)

        p_err = OpenRouterProvider(
            api_key=secret_key,
            selected_model="openrouter/free",
            transport=_mock_transport(single_attempt_handler),
        )
        with pytest.raises(AIProviderError) as exc_info:
            await p_err.generate(AIGenerationRequest(prompt="Hi"))
        assert exc_info.value.ai_error_code == expected_code
        assert call_count["n"] == 1
        assert secret_key not in exc_info.value.message

    # Transient 503 recovers cleanly on retry; 408 maps cleanly when exhausted
    transient_calls = {"n": 0}

    def flaky_503_handler(_req: httpx2.Request) -> httpx2.Response:
        transient_calls["n"] += 1
        if transient_calls["n"] == 1:
            return httpx2.Response(503, headers={"retry-after": "0.02"}, json={"error": {"message": "Upstream overloaded"}})
        return httpx2.Response(200, json={"model": "openrouter/free", "choices": [{"message": {"content": "Retry OK"}, "finish_reason": "stop"}]})

    p_503 = OpenRouterProvider(api_key=secret_key, selected_model="openrouter/free", transport=_mock_transport(flaky_503_handler))
    res_503 = await p_503.generate(AIGenerationRequest(prompt="Hi"))
    assert transient_calls["n"] == 2
    assert res_503.content == "Retry OK"

    def http_408_handler(_req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(408, headers={"retry-after": "10"}, json={"error": {"message": "Gateway timeout"}})

    p_408 = OpenRouterProvider(api_key=secret_key, selected_model="openrouter/free", transport=_mock_transport(http_408_handler))
    with pytest.raises(AIProviderError) as exc_408:
        await p_408.generate(AIGenerationRequest(prompt="Hi"))
    assert exc_408.value.ai_error_code == AIErrorCode.REQUEST_TIMEOUT

    # Transient 429 RPM with short Retry-After recovers; long Retry-After returns cooldown telemetry cleanly
    rpm_calls = {"n": 0}

    def flaky_429_rpm(_req: httpx2.Request) -> httpx2.Response:
        rpm_calls["n"] += 1
        if rpm_calls["n"] == 1:
            return httpx2.Response(
                429,
                headers={"retry-after": "0.02", "x-ratelimit-limit": "20", "x-ratelimit-remaining": "0"},
                json={"error": {"message": "Rate limit exceeded: too many requests per minute (free-models-per-min)."}},
            )
        return httpx2.Response(200, json={"model": "openrouter/free", "choices": [{"message": {"content": "RPM OK"}, "finish_reason": "stop"}]})

    p_rpm_retry = OpenRouterProvider(api_key=secret_key, selected_model="openrouter/free", transport=_mock_transport(flaky_429_rpm))
    assert (await p_rpm_retry.generate(AIGenerationRequest(prompt="Hi"))).content == "RPM OK"
    assert rpm_calls["n"] == 2

    def persistent_429_rpm(_req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            429,
            headers={"retry-after": "25", "x-ratelimit-limit": "20", "x-ratelimit-remaining": "0"},
            json={"error": {"message": "Too many requests per minute"}},
        )

    conn_429 = await OpenRouterProvider(api_key=secret_key, transport=_mock_transport(persistent_429_rpm)).test_connection()
    assert conn_429.success is False
    assert conn_429.status == ProviderConnectionStatus.ERROR
    assert conn_429.details["rate_limit_kind"] == "rpm"
    assert conn_429.details["retry_after_seconds"] == 25.0
    assert "cooldown_until" in conn_429.details

    # Request cancellation propagates cleanly
    class _SlowTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            await asyncio.sleep(5.0)
            return httpx2.Response(200, json={})

    task = asyncio.create_task(
        OpenRouterProvider(api_key=secret_key, selected_model="openrouter/free", transport=_SlowTransport()).generate(
            AIGenerationRequest(prompt="Cancel me")
        )
    )
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
