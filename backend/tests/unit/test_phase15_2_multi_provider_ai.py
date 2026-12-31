"""Unit tests for Phase 15.2 multi-provider registration, Groq & OpenRouter adapters, and redaction."""

import json

import httpx2
import pytest

from app.ai.configuration import (
    assert_safe_provider_configuration,
    is_groq_chat_model,
    is_openrouter_model_free_tier_verified,
)
from app.ai.exceptions import AIProviderError, sanitize_ai_error_text
from app.ai.models import AIGenerationRequest
from app.ai.provider_registry import (
    build_default_ai_provider_registry,
    is_metadata_free_eligible,
)
from app.ai.providers.groq.provider import GroqProvider
from app.ai.providers.openrouter.provider import OpenRouterProvider
from app.core.constants import AIErrorCode, ProviderConnectionStatus
from app.core.exceptions import ConflictError, DomainValidationError
from app.core.logging import redact_sensitive_text
from app.security.credential_manager import (
    CredentialManager,
    WindowsDPAPICredentialStore,
)


def _mock_transport(handler) -> httpx2.MockTransport:
    return httpx2.MockTransport(handler)


@pytest.mark.unit
def test_default_registry_contains_all_four_free_providers() -> None:
    registry = build_default_ai_provider_registry()
    metas = {meta.provider_id: meta for meta in registry.list_metadata()}
    assert set(metas.keys()) == {"ollama", "gemini", "groq", "openrouter"}

    for meta in metas.values():
        assert is_metadata_free_eligible(meta) is True
        assert meta.requires_payment_method is False
        assert meta.requires_billing_account is False

    assert metas["ollama"].requires_api_key is False
    assert metas["gemini"].requires_api_key is True
    assert metas["groq"].requires_api_key is True
    assert metas["openrouter"].requires_api_key is True

    with pytest.raises(ConflictError):
        registry.register(metas["groq"], lambda **_kw: None)  # type: ignore[arg-type,return-value]


@pytest.mark.unit
@pytest.mark.anyio
async def test_groq_provider_discovery_generation_streaming_and_errors() -> None:
    groq_secret = "gsk_TestGroqUnitSecret998877665544"
    mode = {"error": None}
    seen_json_bodies: list[dict[str, object]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers.get("authorization") == f"Bearer {groq_secret}"
        assert groq_secret not in str(request.url)

        if mode["error"] == "timeout":
            raise httpx2.ReadTimeout("Groq read timeout", request=request)
        if mode["error"] == "connect":
            raise httpx2.ConnectError("Groq unreachable", request=request)
        if mode["error"] == "auth":
            return httpx2.Response(
                401,
                json={"error": {"message": f"Invalid key {groq_secret}", "code": "invalid_api_key"}},
            )
        if mode["error"] == "rate":
            return httpx2.Response(
                429,
                json={"error": {"message": "Rate limit reached (RPM).", "code": "rate_limit_exceeded"}},
            )
        if mode["error"] == "quota":
            return httpx2.Response(
                429,
                json={"error": {"message": "Daily RPD free_tier quota exceeded.", "code": "rate_limit_exceeded"}},
            )

        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "data": [
                        {"id": "llama-3.1-8b-instant", "owned_by": "Meta", "context_window": 131072, "active": True},
                        {"id": "whisper-large-v3", "owned_by": "OpenAI", "context_window": 448, "active": True},
                        {"id": "inactive-old-model", "owned_by": "Meta", "active": False},
                    ]
                },
            )

        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            seen_json_bodies.append(body)
            if body.get("stream"):
                sse = (
                    b'data: {"model":"llama-3.1-8b-instant","choices":[{"index":0,"delta":{"content":"Groq "}}]}\n\n'
                    b'data: {"model":"llama-3.1-8b-instant","choices":[{"index":0,"delta":{"content":"ready"},"finish_reason":"stop"}],"usage":{"prompt_tokens":6,"completion_tokens":2,"total_tokens":8}}\n\n'
                    b"data: [DONE]\n\n"
                )
                return httpx2.Response(200, content=sse)
            if body.get("response_format", {}).get("type") == "json_object":
                return httpx2.Response(
                    200,
                    json={
                        "model": "llama-3.1-8b-instant",
                        "choices": [{"message": {"content": '{"status":"ok"}'}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens":10, "completion_tokens":4, "total_tokens":14},
                    },
                )
            return httpx2.Response(
                200,
                json={
                    "model": "llama-3.1-8b-instant",
                    "choices": [{"message": {"content": "Groq reply"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens":5, "completion_tokens":2, "total_tokens":7},
                },
            )
        return httpx2.Response(404)

    provider = GroqProvider(
        api_key=groq_secret,
        selected_model="llama-3.1-8b-instant",
        transport=_mock_transport(handler),
    )

    conn = await provider.test_connection()
    assert conn.success is True
    assert conn.status == ProviderConnectionStatus.CONNECTED
    assert conn.available_models_count == 1  # whisper + inactive excluded

    models = await provider.list_models()
    assert [m.id for m in models] == ["llama-3.1-8b-instant"]
    assert models[0].context_window == 131072

    text_res = await provider.generate(AIGenerationRequest(prompt="Say hi"))
    assert text_res.content == "Groq reply"
    assert text_res.usage.total_tokens == 7

    # Prompt omits keyword "json", adapter must inject JSON instruction automatically for OpenAI mode
    json_res = await provider.generate(AIGenerationRequest(prompt="Health check", response_format="json"))
    assert json_res.structured_output == {"status": "ok"}
    assert "json" in json.dumps(seen_json_bodies[-1]["messages"]).lower()

    chunks = [chunk async for chunk in provider.generate_stream(AIGenerationRequest(prompt="Hi", stream=True))]
    assert "".join(c.delta for c in chunks) == "Groq ready"
    assert chunks[-1].done is True
    assert chunks[-1].usage and chunks[-1].usage.total_tokens == 8

    for err_mode, expected_code in (
        ("auth", AIErrorCode.AUTHENTICATION_FAILED),
        ("rate", AIErrorCode.RATE_LIMIT_EXCEEDED),
        ("quota", AIErrorCode.FREE_QUOTA_EXHAUSTED),
        ("timeout", AIErrorCode.REQUEST_TIMEOUT),
        ("connect", AIErrorCode.CONNECTION_FAILED),
    ):
        mode["error"] = err_mode
        with pytest.raises(AIProviderError) as exc_info:
            await provider.generate(AIGenerationRequest(prompt="Fail"))
        assert exc_info.value.ai_error_code == expected_code
        assert groq_secret not in exc_info.value.message

    mode["error"] = "auth"
    failed_conn = await provider.test_connection()
    assert failed_conn.success is False
    assert failed_conn.status == ProviderConnectionStatus.ERROR
    assert groq_secret not in failed_conn.message

    # Dynamic live /models resolution when selected_model is None picks active model (not retired hardcode)
    mode["error"] = None

    def auto_handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"data": [{"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072, "active": True}]},
            )
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            assert body["model"] == "openai/gpt-oss-20b"
            return httpx2.Response(
                200,
                json={
                    "model": "openai/gpt-oss-20b",
                    "choices": [{"message": {"content": "Auto-selected model works"}, "finish_reason": "stop"}],
                },
            )
        return httpx2.Response(404)

    auto_provider = GroqProvider(
        api_key=groq_secret,
        selected_model=None,
        transport=_mock_transport(auto_handler),
    )
    auto_res = await auto_provider.generate(AIGenerationRequest(prompt="Dynamic test"))
    assert auto_res.model == "openai/gpt-oss-20b"
    assert auto_res.content == "Auto-selected model works"


@pytest.mark.unit
@pytest.mark.anyio
async def test_openrouter_provider_free_filtering_headers_streaming_and_errors() -> None:
    or_secret = "sk-or-v1-UnitTestSecretValue0011223344"
    mode = {"error": None}

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers.get("authorization") == f"Bearer {or_secret}"
        assert request.headers.get("x-title") == "Personal Automation Bot"
        assert "http-referer" in request.headers

        if mode["error"] == "payment":
            return httpx2.Response(
                402,
                json={"error": {"message": f"Insufficient credits for key {or_secret}"}},
            )
        if mode["error"] == "quota":
            return httpx2.Response(
                429,
                json={"error": {"message": "Free tier daily quota exceeded."}},
            )
        if mode["error"] == "timeout":
            raise httpx2.ReadTimeout("OpenRouter timeout", request=request)

        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "openrouter/free",
                            "name": "Free Auto Router",
                            "context_length": 128000,
                            "pricing": {"prompt": "0", "completion": "0"},
                        },
                        {
                            "id": "meta-llama/llama-3.3-70b-instruct:free",
                            "name": "Llama 3.3 70B (free)",
                            "context_length": 131072,
                            "pricing": {"prompt": "0", "completion": "0"},
                        },
                        {
                            "id": "sneaky/nonzero:free",
                            "name": "Not actually zero priced",
                            "pricing": {"prompt": "0.0001", "completion": "0"},
                        },
                        {
                            "id": "openai/gpt-4o",
                            "name": "GPT-4o (paid)",
                            "pricing": {"prompt": "0.000005", "completion": "0.000015"},
                        },
                    ]
                },
            )

        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("stream"):
                return httpx2.Response(
                    200,
                    content=(
                        b'data: {"model":"openrouter/free","choices":[{"index":0,"delta":{"content":"OpenRouter "}}]}\n\n'
                        b'data: {"model":"openrouter/free","choices":[{"index":0,"delta":{"content":"stream"},"finish_reason":"stop"}]}\n\n'
                        b"data: [DONE]\n\n"
                    ),
                )
            return httpx2.Response(
                200,
                json={
                    "model": str(body["model"]),
                    "choices": [{"message": {"content": '{"route":"free"}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12},
                },
            )
        return httpx2.Response(404)

    provider = OpenRouterProvider(
        api_key=or_secret,
        selected_model="openrouter/free",
        transport=_mock_transport(handler),
    )

    conn = await provider.test_connection()
    assert conn.success is True
    assert conn.available_models_count == 2
    assert conn.details["excluded_non_free_models"] == 2

    models = await provider.list_models()
    assert [m.id for m in models] == ["openrouter/free", "meta-llama/llama-3.3-70b-instruct:free"]

    json_res = await provider.generate(
        AIGenerationRequest(
            prompt="Return JSON",
            model="meta-llama/llama-3.3-70b-instruct:free",
            response_format="json",
        )
    )
    assert json_res.structured_output == {"route": "free"}

    streamed = [c async for c in provider.generate_stream(AIGenerationRequest(prompt="Stream", stream=True))]
    assert "".join(c.delta for c in streamed) == "OpenRouter stream"
    assert streamed[-1].done is True

    # Reject paid or nonzero OpenRouter models under strict zero-cost policy
    assert is_openrouter_model_free_tier_verified("openrouter/free") is True
    assert is_openrouter_model_free_tier_verified("google/gemma-3-27b-it:free", {"prompt": "0", "completion": "0"}) is True
    assert is_openrouter_model_free_tier_verified("openai/gpt-4o") is False
    assert is_openrouter_model_free_tier_verified("sneaky/nonzero:free", {"prompt": "0.001", "completion": "0"}) is False
    assert is_groq_chat_model("whisper-large-v3-turbo") is False
    assert is_groq_chat_model("llama-3.3-70b-versatile") is True

    with pytest.raises(AIProviderError) as paid_exc:
        await provider.generate(AIGenerationRequest(prompt="Hi", model="openai/gpt-4o"))
    assert paid_exc.value.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED

    for err_mode, expected_code in (
        ("payment", AIErrorCode.PAID_PROVIDER_BLOCKED),
        ("quota", AIErrorCode.FREE_QUOTA_EXHAUSTED),
        ("timeout", AIErrorCode.REQUEST_TIMEOUT),
    ):
        mode["error"] = err_mode
        with pytest.raises(AIProviderError) as exc_info:
            await provider.generate(AIGenerationRequest(prompt="Fail"))
        assert exc_info.value.ai_error_code == expected_code
        assert or_secret not in exc_info.value.message


@pytest.mark.unit
def test_multi_provider_credential_redaction_and_vault_encryption(tmp_path) -> None:
    groq_key = "gsk_LiveSecretValue1234567890"
    or_key = "sk-or-v1-LiveSecretValue1234567890"
    gem_key = "AIzaSyLiveSecretValue1234567890"

    assert groq_key not in redact_sensitive_text(f"Header Bearer {groq_key} token={groq_key}")
    assert or_key not in redact_sensitive_text(f"OpenRouter failed for {or_key}")
    assert gem_key not in sanitize_ai_error_text(f"Gemini error with {gem_key}")

    for raw in (groq_key, or_key, gem_key):
        with pytest.raises(DomainValidationError):
            assert_safe_provider_configuration({"custom_field": raw})

    vault_file = tmp_path / "ai_multi.vault"
    cred_mgr = CredentialManager(store=WindowsDPAPICredentialStore(vault_file))
    cred_mgr.set_secret("ai.groq.api_key", groq_key)
    cred_mgr.set_secret("ai.openrouter.api_key", or_key)
    cred_mgr.set_secret("ai.gemini.api_key", gem_key)

    raw_bytes = vault_file.read_bytes()
    assert groq_key.encode("utf-8") not in raw_bytes
    assert or_key.encode("utf-8") not in raw_bytes
    assert gem_key.encode("utf-8") not in raw_bytes

    assert cred_mgr.get_secret("ai.groq.api_key") == groq_key
    assert cred_mgr.get_secret("ai.openrouter.api_key") == or_key
    cred_mgr.delete_secret("ai.groq.api_key")
    assert cred_mgr.get_secret("ai.groq.api_key") is None
