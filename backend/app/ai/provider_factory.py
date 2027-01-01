"""Factory instantiating configured AIProvider adapters with secure credentials."""

import httpx2

from app.ai.base import AIProvider
from app.ai.configuration import (
    OLLAMA_PROVIDER_ID,
    PROVIDER_DEFAULT_BASE_URLS,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import QUALIFYING_FREE_PRICING_CATEGORIES
from app.ai.provider_registry import AIProviderRegistry, is_metadata_free_eligible
from app.core.config import Settings
from app.core.constants import AIErrorCode, ProviderPricingCategory
from app.models.ai_provider import AIProviderConfig
from app.security.credential_manager import CredentialManager


def verify_persisted_row_free_eligible(row: AIProviderConfig) -> None:
    """Reject any persisted provider config violating the strict zero-cost policy."""
    try:
        pricing = ProviderPricingCategory(row.pricing_category)
    except ValueError as exc:
        raise AIProviderError(
            AIErrorCode.PAID_PROVIDER_BLOCKED,
            f"Provider '{row.provider_id}' has unrecognized pricing category '{row.pricing_category}'.",
            provider_id=row.provider_id,
        ) from exc

    if pricing not in QUALIFYING_FREE_PRICING_CATEGORIES:
        raise AIProviderError(
            AIErrorCode.PAID_PROVIDER_BLOCKED,
            f"Provider '{row.provider_id}' ({pricing.value}) is blocked by the zero-cost policy. "
            "Paid or trial-only providers cannot be activated.",
            provider_id=row.provider_id,
            details={"pricing_category": pricing.value},
        )
    if row.requires_payment_method or row.requires_billing_account:
        raise AIProviderError(
            AIErrorCode.PAID_PROVIDER_BLOCKED,
            f"Provider '{row.provider_id}' requires payment or billing activation and is blocked.",
            provider_id=row.provider_id,
        )


class AIProviderFactory:
    """Build ready-to-run AIProvider instances from persisted state and encrypted secrets."""

    def __init__(
        self,
        *,
        registry: AIProviderRegistry,
        settings: Settings,
        credential_manager: CredentialManager,
        transport_overrides: dict[str, httpx2.AsyncBaseTransport] | None = None,
    ) -> None:
        self.registry = registry
        self.settings = settings
        self.credential_manager = credential_manager
        self.transport_overrides: dict[str, httpx2.AsyncBaseTransport] = (
            dict(transport_overrides) if transport_overrides else {}
        )

    def set_transport_override(
        self,
        provider_id: str,
        transport: httpx2.AsyncBaseTransport | None,
    ) -> None:
        """Attach or clear a custom HTTP transport (used in tests without live network calls)."""
        normalized = provider_id.strip().lower()
        if transport is None:
            self.transport_overrides.pop(normalized, None)
        else:
            self.transport_overrides[normalized] = transport

    def create_provider(
        self,
        row: AIProviderConfig,
        *,
        selected_model_override: str | None = None,
        timeout_override: float | None = None,
    ) -> AIProvider:
        """Instantiate an eligible AIProvider with decrypted credentials injected in memory."""
        verify_persisted_row_free_eligible(row)

        entry = self.registry.get_entry(row.provider_id)
        if not is_metadata_free_eligible(entry.metadata):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Registered provider '{row.provider_id}' violates the zero-cost policy.",
                provider_id=row.provider_id,
            )

        config = dict(row.configuration or {})
        default_base_url = (
            self.settings.ai_ollama_base_url
            if row.provider_id == OLLAMA_PROVIDER_ID
            else PROVIDER_DEFAULT_BASE_URLS.get(row.provider_id, "")
        )
        base_url = str(config.get("base_url") or default_base_url)

        raw_timeout = timeout_override or config.get("timeout_seconds") or self.settings.ai_request_timeout_seconds
        try:
            timeout_seconds = float(raw_timeout)
        except (TypeError, ValueError):
            timeout_seconds = self.settings.ai_request_timeout_seconds

        raw_connect_timeout = config.get("connect_timeout_seconds")
        try:
            connect_timeout_seconds = (
                float(raw_connect_timeout) if raw_connect_timeout is not None else 10.0
            )
        except (TypeError, ValueError):
            connect_timeout_seconds = 10.0

        raw_temp = config.get("temperature")
        try:
            default_temperature = float(raw_temp) if raw_temp is not None else None
        except (TypeError, ValueError):
            default_temperature = None

        raw_max_tokens = config.get("max_tokens")
        try:
            default_max_tokens = int(raw_max_tokens) if raw_max_tokens is not None else None
        except (TypeError, ValueError):
            default_max_tokens = None

        api_key: str | None = None
        if entry.metadata.requires_api_key and entry.metadata.credential_key:
            api_key = self.credential_manager.get_secret(entry.metadata.credential_key)

        effective_model = selected_model_override or row.selected_model
        free_models_only = bool(config.get("free_models_only", True))
        raw_catalog = config.get("openrouter_models_catalog")
        cached_models = raw_catalog if isinstance(raw_catalog, dict) else None
        raw_fetched_at = config.get("openrouter_catalog_fetched_at")
        catalog_fetched_at = str(raw_fetched_at) if isinstance(raw_fetched_at, str) else None

        provider = entry.builder(
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            default_temperature=default_temperature,
            default_max_tokens=default_max_tokens,
            free_models_only=free_models_only,
            cached_models=cached_models,
            catalog_fetched_at=catalog_fetched_at,
            is_enabled=row.is_enabled,
            is_available=row.is_available,
            selected_model=effective_model,
            transport=self.transport_overrides.get(row.provider_id),
        )
        return provider
