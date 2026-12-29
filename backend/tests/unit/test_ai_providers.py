"""Unit tests for Ollama, Google Gemini Free Tier, zero-cost policy, and error normalization."""

import json
from types import SimpleNamespace

import httpx2
import pytest

from app.ai.configuration import (
    assert_safe_provider_configuration,
    is_gemini_model_free_tier_verified,
    is_ollama_local_model_tag,
)
from app.ai.exceptions import AIProviderError, sanitize_ai_error_text
from app.ai.models import AIGenerationRequest, AIProviderMetadata
from app.ai.provider_registry import AIProviderRegistry, is_metadata_free_eligible
from app.ai.providers.gemini.provider import GeminiProvider
from app.ai.providers.ollama.client import detect_hardware_and_recommendations
from app.ai.providers.ollama.provider import OllamaProvider
from app.core.constants import (
    AIErrorCode,
    ProviderConnectionStatus,
    ProviderPricingCategory,
    ProviderType,
)
from app.core.exceptions import ConflictError, DomainValidationError


def _mock_transport(handler) -> httpx2.MockTransport:
    return httpx2.MockTransport(handler)


@pytest.mark.unit
@pytest.mark.anyio
async def test_ollama_provider_discovery_generation_streaming_and_pull() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/api/tags":
            return httpx2.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "llama3.2:3b",
                            "size": 2_000_000_000,
                            "details": {"family": "llama", "parameter_size": "3B", "quantization_level": "Q4_K_M"},
                        },
                        {
                            "name": "deepseek-v3:cloud",
                            "size": 0,
                            "details": {"family": "deepseek"},
                        },
                    ]
                },
            )
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.1"})
        if request.url.path == "/api/chat":
            payload = json.loads(request.content.decode("utf-8"))
            if payload.get("stream"):
                ndjson = (
                    b'{"model":"llama3.2:3b","message":{"role":"assistant","content":"Hello "},"done":false}\n'
                    b'{"model":"llama3.2:3b","message":{"role":"assistant","content":"world!"},"done":true,"done_reason":"stop","prompt_eval_count":10,"eval_count":4}\n'
                )
                return httpx2.Response(200, content=ndjson)
            if payload.get("format") == "json":
                return httpx2.Response(
                    200,
                    json={
                        "model": "llama3.2:3b",
                        "message": {"role": "assistant", "content": '```json\n{"status": "ok"}\n```'},
                        "done": True,
                        "done_reason": "stop",
                        "prompt_eval_count": 12,
                        "eval_count": 6,
                    },
                )
            return httpx2.Response(
                200,
                json={
                    "model": "llama3.2:3b",
                    "message": {"role": "assistant", "content": "Local ready."},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 8,
                    "eval_count": 3,
                },
            )
        if request.url.path == "/api/pull":
            return httpx2.Response(200, json={"status": "success"})
        return httpx2.Response(404, json={"error": "not found"})

    provider = OllamaProvider(
        selected_model="llama3.2:3b",
        transport=_mock_transport(handler),
    )

    conn = await provider.test_connection()
    assert conn.success is True
    assert conn.status == ProviderConnectionStatus.CONNECTED
    assert conn.available_models_count == 1  # :cloud tag filtered out

    models = await provider.list_models()
    assert [m.id for m in models] == ["llama3.2:3b"]

    text_res = await provider.generate(AIGenerationRequest(prompt="Hi"))
    assert text_res.content == "Local ready."
    assert text_res.usage.total_tokens == 11

    json_res = await provider.generate(AIGenerationRequest(prompt="JSON", response_format="json"))
    assert json_res.structured_output == {"status": "ok"}

    chunks = [chunk async for chunk in provider.generate_stream(AIGenerationRequest(prompt="Hi", stream=True))]
    assert "".join(c.delta for c in chunks) == "Hello world!"
    assert chunks[-1].done is True

    # Pull requires explicit consent and rejects :cloud tags
    with pytest.raises(AIProviderError) as no_consent:
        await provider.pull_model("llama3.2:3b", confirm_download=False)
    assert no_consent.value.ai_error_code == AIErrorCode.UNSUPPORTED_CAPABILITY

    with pytest.raises(AIProviderError) as cloud_pull:
        await provider.pull_model("qwen3:cloud", confirm_download=True)
    assert cloud_pull.value.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED

    pull_ok = await provider.pull_model("llama3.2:3b", confirm_download=True)
    assert pull_ok.completed is True


@pytest.mark.unit
@pytest.mark.anyio
async def test_ollama_error_normalization() -> None:
    def connect_fail(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused")

    unreachable = OllamaProvider(selected_model="llama3.2:3b", transport=_mock_transport(connect_fail))
    conn = await unreachable.test_connection()
    assert conn.success is False
    assert conn.status == ProviderConnectionStatus.DISCONNECTED
    with pytest.raises(AIProviderError) as conn_exc:
        await unreachable.generate(AIGenerationRequest(prompt="Hi"))
    assert conn_exc.value.ai_error_code == AIErrorCode.CONNECTION_FAILED

    def missing_model(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"error": "model 'missing:latest' not found"})

    not_found_provider = OllamaProvider(selected_model="missing:latest", transport=_mock_transport(missing_model))
    with pytest.raises(AIProviderError) as nf_exc:
        await not_found_provider.generate(AIGenerationRequest(prompt="Hi"))
    assert nf_exc.value.ai_error_code == AIErrorCode.MODEL_NOT_FOUND

    def timeout_fail(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("Timed out")

    timed_out = OllamaProvider(selected_model="llama3.2:3b", transport=_mock_transport(timeout_fail))
    with pytest.raises(AIProviderError) as to_exc:
        await timed_out.generate(AIGenerationRequest(prompt="Hi"))
    assert to_exc.value.ai_error_code == AIErrorCode.REQUEST_TIMEOUT

    def bad_json(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"{not-json")

    invalid = OllamaProvider(selected_model="llama3.2:3b", transport=_mock_transport(bad_json))
    with pytest.raises(AIProviderError) as inv_exc:
        await invalid.generate(AIGenerationRequest(prompt="Hi"))
    assert inv_exc.value.ai_error_code == AIErrorCode.INVALID_RESPONSE

    def oom_error(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, json={"error": "model requires more system memory (12.4 GiB)"})

    oom = OllamaProvider(selected_model="llama3.1:8b", transport=_mock_transport(oom_error))
    with pytest.raises(AIProviderError) as oom_exc:
        await oom.generate(AIGenerationRequest(prompt="Hi"))
    assert oom_exc.value.ai_error_code == AIErrorCode.MODEL_NOT_AVAILABLE


@pytest.mark.unit
@pytest.mark.anyio
async def test_gemini_provider_auth_free_models_errors_and_redaction() -> None:
    observed_headers: list[tuple[str, str | None]] = []
    secret_key = "AIzaTestFakeSecretKey9876543210"

    def handler(request: httpx2.Request) -> httpx2.Response:
        observed_headers.append((str(request.url), request.headers.get("x-goog-api-key")))
        assert secret_key not in str(request.url)

        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "displayName": "Gemini 2.5 Flash",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-2.5-flash-lite",
                            "displayName": "Gemini 2.5 Flash-Lite",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-2.5-pro",
                            "displayName": "Gemini 2.5 Pro",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )
        if request.url.path.endswith(":generateContent"):
            return httpx2.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {"role": "model", "parts": [{"text": '{"verified": true}'}]},
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 9,
                        "candidatesTokenCount": 4,
                        "totalTokenCount": 13,
                    },
                },
            )
        if request.url.path.endswith(":streamGenerateContent"):
            sse = (
                b'data: {"candidates":[{"content":{"parts":[{"text":"Free "}]}}]}\n\n'
                b'data: {"candidates":[{"content":{"parts":[{"text":"stream"}]},"finishReason":"STOP"}],"usageMetadata":{"promptTokenCount":5,"candidatesTokenCount":2,"totalTokenCount":7}}\n\n'
            )
            return httpx2.Response(200, content=sse)
        return httpx2.Response(404, json={"error": {"message": "Not found"}})

    provider = GeminiProvider(
        api_key=secret_key,
        selected_model="gemini-2.5-flash",
        transport=_mock_transport(handler),
    )

    conn = await provider.test_connection()
    assert conn.success is True
    assert conn.available_models_count == 2  # gemini-2.5-pro excluded cleanly
    assert observed_headers[0][1] == secret_key

    models = await provider.list_models()
    assert [m.id for m in models] == ["gemini-2.5-flash", "gemini-2.5-flash-lite"]

    json_res = await provider.generate(
        AIGenerationRequest(prompt="Verify", response_format="json", json_schema={"type": "OBJECT"})
    )
    assert json_res.structured_output == {"verified": True}
    assert json_res.usage.total_tokens == 13

    chunks = [c async for c in provider.generate_stream(AIGenerationRequest(prompt="Stream", stream=True))]
    assert "".join(c.delta for c in chunks) == "Free stream"
    assert chunks[-1].done is True

    # Paid-only model blocked BEFORE any network call
    with pytest.raises(AIProviderError) as paid_exc:
        await provider.generate(AIGenerationRequest(prompt="Hi", model="gemini-2.5-pro"))
    assert paid_exc.value.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED


@pytest.mark.unit
@pytest.mark.anyio
async def test_gemini_error_cases_and_secret_scrubbing() -> None:
    secret_key = "AIzaEchoedSecret1234567890123"

    def auth_fail(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            401,
            json={"error": {"status": "UNAUTHENTICATED", "message": f"Invalid key {secret_key}"}},
        )

    p_auth = GeminiProvider(api_key=secret_key, transport=_mock_transport(auth_fail))
    with pytest.raises(AIProviderError) as auth_exc:
        await p_auth.list_models()
    assert auth_exc.value.ai_error_code == AIErrorCode.AUTHENTICATION_FAILED
    assert secret_key not in auth_exc.value.message

    def rate_limit(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            429,
            json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Too many requests per minute"}},
        )

    p_rate = GeminiProvider(api_key=secret_key, transport=_mock_transport(rate_limit))
    with pytest.raises(AIProviderError) as rate_exc:
        await p_rate.generate(AIGenerationRequest(prompt="Hi"))
    assert rate_exc.value.ai_error_code == AIErrorCode.RATE_LIMIT_EXCEEDED

    def quota_exhausted(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            429,
            json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "You exceeded your current quota on free_tier daily limit."}},
        )

    p_quota = GeminiProvider(api_key=secret_key, transport=_mock_transport(quota_exhausted))
    with pytest.raises(AIProviderError) as quota_exc:
        await p_quota.generate(AIGenerationRequest(prompt="Hi"))
    assert quota_exc.value.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED
    assert "Ollama" in quota_exc.value.message

    def timeout_err(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("Timed out")

    p_to = GeminiProvider(api_key=secret_key, transport=_mock_transport(timeout_err))
    with pytest.raises(AIProviderError) as to_exc:
        await p_to.generate(AIGenerationRequest(prompt="Hi"))
    assert to_exc.value.ai_error_code == AIErrorCode.REQUEST_TIMEOUT

    def malformed(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"candidates": []})

    p_bad = GeminiProvider(api_key=secret_key, transport=_mock_transport(malformed))
    with pytest.raises(AIProviderError) as bad_exc:
        await p_bad.generate(AIGenerationRequest(prompt="Hi"))
    assert bad_exc.value.ai_error_code == AIErrorCode.INVALID_RESPONSE


@pytest.mark.unit
def test_eligibility_registry_and_hardware_recommendations(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = AIProviderRegistry()
    meta = AIProviderMetadata(
        provider_id="custom_free",
        provider_name="Custom Free",
        provider_type=ProviderType.LOCAL,
        pricing_category=ProviderPricingCategory.FREE_LOCAL,
        requires_api_key=False,
        requires_payment_method=False,
        requires_billing_account=False,
        supports_streaming=True,
        supports_structured_output=False,
    )
    registry.register(meta, lambda **_: None)  # type: ignore[arg-type, return-value]
    with pytest.raises(ConflictError):
        registry.register(meta, lambda **_: None)  # type: ignore[arg-type, return-value]

    for blocked_cat in (
        ProviderPricingCategory.PAID,
        ProviderPricingCategory.TRIAL_ONLY,
        ProviderPricingCategory.UNKNOWN,
    ):
        disallowed = AIProviderMetadata(
            provider_id="x",
            provider_name="X",
            provider_type=ProviderType.CLOUD,
            pricing_category=blocked_cat,
            requires_api_key=True,
            requires_payment_method=False,
            requires_billing_account=False,
            supports_streaming=False,
            supports_structured_output=False,
        )
        assert is_metadata_free_eligible(disallowed) is False

    assert is_ollama_local_model_tag("llama3.2:3b") is True
    assert is_ollama_local_model_tag("gpt-oss:cloud") is False
    assert is_gemini_model_free_tier_verified("gemini-2.5-flash") is True
    assert is_gemini_model_free_tier_verified("gemini-2.5-pro") is False

    with pytest.raises(DomainValidationError):
        assert_safe_provider_configuration({"api_key": "secret"})
    with pytest.raises(DomainValidationError):
        assert_safe_provider_configuration({"note": "AIzaRealKeyValue1234567890"})

    assert "AIza" not in sanitize_ai_error_text("Error using AIzaTestFakeKey1234567890123")

    monkeypatch.setattr(
        "app.ai.providers.ollama.client.psutil.virtual_memory",
        lambda: SimpleNamespace(total=4 * 1024**3, available=2 * 1024**3),
    )
    monkeypatch.setattr(
        "app.ai.providers.ollama.client.psutil.disk_usage",
        lambda _p: SimpleNamespace(free=20 * 1024**3),
    )
    monkeypatch.setattr("app.ai.providers.ollama.client.psutil.cpu_count", lambda logical=True: 4)
    profile, recs = detect_hardware_and_recommendations(".")
    assert profile.tier == "low_memory"
    rec_map = {r.model: r.recommended_for_host for r in recs}
    assert rec_map["llama3.2:1b"] is True
    assert rec_map["llama3.1:8b"] is False
