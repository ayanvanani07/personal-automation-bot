"""Integration tests for AIProviderManager, switching, zero paid fallback, and secret safety."""

from pathlib import Path

import httpx2
import pytest
from sqlalchemy import select

from app.ai import (
    AIProviderError,
    AIProviderFactory,
    AIProviderManager,
    build_default_ai_provider_registry,
)
from app.ai.models import AIProviderMetadata
from app.ai.schemas import (
    AIConfigurationUpdateRequest,
    AIGenerateRequest,
    AIProviderPatchRequest,
)
from app.ai.services import ai_service, connection_service, provider_status_service
from app.core.constants import (
    AIErrorCode,
    ProviderConnectionStatus,
    ProviderPricingCategory,
    ProviderType,
)
from app.models.ai_provider import AIProviderConfig
from app.models.app_setting import AppSetting
from app.models.execution_log import ExecutionLog
from app.security.credential_manager import CredentialManager, InMemoryCredentialStore


def _build_manager(isolated_settings) -> tuple[AIProviderManager, CredentialManager]:
    cred_mgr = CredentialManager(InMemoryCredentialStore())
    registry = build_default_ai_provider_registry()
    factory = AIProviderFactory(
        registry=registry,
        settings=isolated_settings,
        credential_manager=cred_mgr,
    )
    return AIProviderManager(registry=registry, factory=factory), cred_mgr


@pytest.mark.integration
@pytest.mark.anyio
async def test_provider_switching_without_paid_fallback_or_secret_leaks(
    db_session,
    isolated_settings,
) -> None:
    manager, cred_mgr = _build_manager(isolated_settings)
    manager.sync_providers_to_db(db_session)

    ollama_calls = 0

    def ollama_handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal ollama_calls
        ollama_calls += 1
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": [{"name": "llama3.2:1b", "details": {}}]})
        if request.url.path == "/api/version":
            return httpx2.Response(200, json={"version": "0.6.1"})
        if request.url.path == "/api/chat":
            return httpx2.Response(
                200,
                json={"model": "llama3.2:1b", "message": {"role": "assistant", "content": "From Ollama"}, "done": True},
            )
        return httpx2.Response(404)

    gemini_mode = {"quota_exhausted": False}
    fake_gemini_key = "AIzaIntegrationTestSecretKey00112233"

    def gemini_handler(request: httpx2.Request) -> httpx2.Response:
        if gemini_mode["quota_exhausted"]:
            return httpx2.Response(
                429,
                json={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded for free_tier"}},
            )
        if request.url.path.endswith("/models"):
            return httpx2.Response(
                200,
                json={"models": [{"name": "models/gemini-2.5-flash-lite", "supportedGenerationMethods": ["generateContent"]}]},
            )
        if request.url.path.endswith(":generateContent"):
            return httpx2.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "From Gemini"}]}, "finishReason": "STOP"}]},
            )
        return httpx2.Response(404)

    manager.factory.set_transport_override("ollama", httpx2.MockTransport(ollama_handler))
    manager.factory.set_transport_override("gemini", httpx2.MockTransport(gemini_handler))

    # 1. Default provider works locally with ZERO credentials
    assert manager.get_selected_provider_id(db_session) == "ollama"
    assert cred_mgr.list_masked() == []

    provider_status_service.update_provider(
        db_session,
        manager,
        "ollama",
        AIProviderPatchRequest(selected_model="llama3.2:1b"),
    )
    ollama_conn = await connection_service.test_provider_connection(db_session, manager, "ollama")
    assert ollama_conn.status == ProviderConnectionStatus.CONNECTED

    ollama_gen = await ai_service.generate_response(
        db_session,
        manager,
        AIGenerateRequest(prompt="Say hello"),
    )
    assert ollama_gen.provider_id == "ollama"
    assert ollama_gen.content == "From Ollama"

    # 2. Configure Gemini API key securely & switch via unified configuration
    provider_status_service.update_provider(
        db_session,
        manager,
        "gemini",
        AIProviderPatchRequest(api_key=fake_gemini_key, selected_model="gemini-2.5-flash-lite"),
    )
    provider_status_service.update_configuration(
        db_session,
        manager,
        AIConfigurationUpdateRequest(selected_provider_id="gemini"),
    )
    gemini_gen = await ai_service.generate_response(
        db_session,
        manager,
        AIGenerateRequest(prompt="Say hello"),
    )
    assert gemini_gen.provider_id == "gemini"
    assert gemini_gen.content == "From Gemini"

    # 3. Quota exhaustion must stop cleanly and NEVER silently switch back to Ollama or paid tiers
    calls_before = ollama_calls
    gemini_mode["quota_exhausted"] = True
    with pytest.raises(AIProviderError) as exc_info:
        await ai_service.generate_response(db_session, manager, AIGenerateRequest(prompt="Again"))
    assert exc_info.value.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED
    assert ollama_calls == calls_before

    gemini_row = manager.get_provider_row(db_session, "gemini")
    assert gemini_row.connection_status == ProviderConnectionStatus.QUOTA_EXHAUSTED.value
    assert gemini_row.is_available is False

    # 4. Verify zero secret leakage across database tables and logs
    all_providers = list(db_session.scalars(select(AIProviderConfig)).all())
    all_settings = list(db_session.scalars(select(AppSetting)).all())
    all_logs = list(db_session.scalars(select(ExecutionLog)).all())
    dumped = repr((all_providers, all_settings, all_logs))
    assert fake_gemini_key not in dumped


@pytest.mark.integration
def test_paid_provider_tampering_is_blocked_at_runtime(db_session, isolated_settings) -> None:
    manager, _ = _build_manager(isolated_settings)
    paid_meta = AIProviderMetadata(
        provider_id="paid_cloud",
        provider_name="Paid Cloud",
        provider_type=ProviderType.CLOUD,
        pricing_category=ProviderPricingCategory.PAID,
        requires_api_key=True,
        requires_payment_method=True,
        requires_billing_account=True,
        supports_streaming=True,
        supports_structured_output=True,
    )
    manager.registry.register(paid_meta, lambda **_: None)  # type: ignore[arg-type, return-value]
    manager.sync_providers_to_db(db_session)

    with pytest.raises(AIProviderError) as exc_info:
        manager.resolve_provider(db_session, "paid_cloud")
    assert exc_info.value.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED


@pytest.mark.unit
def test_ai_package_does_not_import_tools_or_approval_bypass() -> None:
    ai_dir = Path(__file__).resolve().parents[2] / "app" / "ai"
    forbidden = ("app.tools", "permission_manager", "approval_manager", "subprocess")
    for py_file in ai_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in content, f"Forbidden token '{token}' found in {py_file}"
