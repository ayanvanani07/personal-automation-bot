"""Provider registry preventing duplicate registrations and exposing metadata."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx2

from app.ai.base import AIProvider
from app.ai.configuration import DEFAULT_PROVIDER_SPECS
from app.ai.exceptions import AIProviderError
from app.ai.models import QUALIFYING_FREE_PRICING_CATEGORIES, AIProviderMetadata
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.groq import GroqProvider
from app.ai.providers.ollama import OllamaProvider
from app.ai.providers.openrouter import OpenRouterProvider
from app.core.constants import AIErrorCode
from app.core.exceptions import ConflictError

ProviderBuilder = Callable[..., AIProvider]


@dataclass(frozen=True)
class RegisteredProviderEntry:
    """Registered provider descriptor paired with its adapter builder."""

    metadata: AIProviderMetadata
    builder: ProviderBuilder


def is_metadata_free_eligible(metadata: AIProviderMetadata) -> bool:
    """Return True only when a provider satisfies the zero-cost policy."""
    return (
        metadata.pricing_category in QUALIFYING_FREE_PRICING_CATEGORIES
        and not metadata.requires_payment_method
        and not metadata.requires_billing_account
    )


class AIProviderRegistry:
    """Registry managing supported AI provider adapters and their metadata."""

    def __init__(self) -> None:
        self._entries: dict[str, RegisteredProviderEntry] = {}

    def register(
        self,
        metadata: AIProviderMetadata,
        builder: ProviderBuilder,
    ) -> None:
        """Register an AI provider adapter, rejecting duplicate IDs."""
        normalized_id = metadata.provider_id.strip().lower()
        if normalized_id in self._entries:
            raise ConflictError(
                f"AI provider '{normalized_id}' is already registered.",
                details={"provider_id": normalized_id},
            )
        self._entries[normalized_id] = RegisteredProviderEntry(
            metadata=metadata,
            builder=builder,
        )

    def get_entry(self, provider_id: str) -> RegisteredProviderEntry:
        """Retrieve a registered provider entry or raise PROVIDER_NOT_FOUND."""
        normalized_id = provider_id.strip().lower()
        entry = self._entries.get(normalized_id)
        if entry is None:
            raise AIProviderError(
                AIErrorCode.PROVIDER_NOT_FOUND,
                f"AI provider '{provider_id}' is not registered.",
                provider_id=normalized_id,
            )
        return entry

    def get_metadata(self, provider_id: str) -> AIProviderMetadata:
        return self.get_entry(provider_id).metadata

    def list_metadata(self) -> list[AIProviderMetadata]:
        return [self._entries[key].metadata for key in sorted(self._entries.keys())]

    def has_provider(self, provider_id: str) -> bool:
        return provider_id.strip().lower() in self._entries


def _build_ollama_provider(
    *,
    base_url: str,
    timeout_seconds: float,
    connect_timeout_seconds: float = 10.0,
    default_temperature: float | None = None,
    default_max_tokens: int | None = None,
    is_enabled: bool,
    is_available: bool,
    selected_model: str | None,
    transport: httpx2.AsyncBaseTransport | None = None,
    **_extra: Any,
) -> AIProvider:
    return OllamaProvider(
        base_url=base_url,
        timeout_seconds=timeout_seconds,
        connect_timeout_seconds=connect_timeout_seconds,
        default_temperature=default_temperature,
        default_max_tokens=default_max_tokens,
        is_enabled=is_enabled,
        is_available=is_available,
        selected_model=selected_model,
        transport=transport,
    )


def _make_extended_cloud_builder(provider_cls: type[AIProvider]) -> ProviderBuilder:
    def _builder(
        *,
        api_key: str | None = None,
        base_url: str,
        timeout_seconds: float,
        connect_timeout_seconds: float = 10.0,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        is_enabled: bool,
        is_available: bool,
        selected_model: str | None,
        transport: httpx2.AsyncBaseTransport | None = None,
        **_extra: Any,
    ) -> AIProvider:
        return provider_cls(  # type: ignore[call-arg]
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            default_temperature=default_temperature,
            default_max_tokens=default_max_tokens,
            is_enabled=is_enabled,
            is_available=is_available,
            selected_model=selected_model,
            transport=transport,
        )

    return _builder


def _make_openrouter_builder() -> ProviderBuilder:
    def _builder(
        *,
        api_key: str | None = None,
        base_url: str,
        timeout_seconds: float,
        connect_timeout_seconds: float = 15.0,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        free_models_only: bool = True,
        cached_models: dict[str, dict[str, Any]] | None = None,
        catalog_fetched_at: str | None = None,
        is_enabled: bool,
        is_available: bool,
        selected_model: str | None,
        transport: httpx2.AsyncBaseTransport | None = None,
        **_extra: Any,
    ) -> AIProvider:
        return OpenRouterProvider(
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            default_temperature=default_temperature,
            default_max_tokens=default_max_tokens,
            free_models_only=free_models_only,
            cached_models=cached_models,
            catalog_fetched_at=catalog_fetched_at,
            is_enabled=is_enabled,
            is_available=is_available,
            selected_model=selected_model,
            transport=transport,
        )

    return _builder


_BUILTIN_BUILDERS: dict[str, ProviderBuilder] = {
    "ollama": _build_ollama_provider,
    "gemini": _make_extended_cloud_builder(GeminiProvider),
    "groq": _make_extended_cloud_builder(GroqProvider),
    "openrouter": _make_openrouter_builder(),
}


def build_default_ai_provider_registry() -> AIProviderRegistry:
    """Create the default registry with Ollama (primary local), Gemini, Groq, and OpenRouter."""
    registry = AIProviderRegistry()

    for spec in DEFAULT_PROVIDER_SPECS:
        builder = _BUILTIN_BUILDERS[spec.provider_id]
        registry.register(
            AIProviderMetadata(
                provider_id=spec.provider_id,
                provider_name=spec.provider_name,
                provider_type=spec.provider_type,
                pricing_category=spec.pricing_category,
                requires_api_key=spec.requires_api_key,
                requires_payment_method=spec.requires_payment_method,
                requires_billing_account=spec.requires_billing_account,
                supports_streaming=spec.supports_streaming,
                supports_structured_output=spec.supports_structured_output,
                is_enabled=spec.default_enabled,
                free_tier_verified_at=spec.free_tier_verified_at,
                free_tier_notes=spec.free_tier_notes,
                credential_key=spec.credential_key,
                documentation_url=spec.documentation_url,
            ),
            builder,
        )

    return registry
