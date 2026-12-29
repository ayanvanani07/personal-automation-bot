"""Provider registry preventing duplicate registrations and exposing metadata."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx2

from app.ai.base import AIProvider
from app.ai.configuration import PROVIDER_SPEC_BY_ID
from app.ai.exceptions import AIProviderError
from app.ai.models import QUALIFYING_FREE_PRICING_CATEGORIES, AIProviderMetadata
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.ollama import OllamaProvider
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
    is_enabled: bool,
    is_available: bool,
    selected_model: str | None,
    transport: httpx2.AsyncBaseTransport | None = None,
    **_extra: Any,
) -> AIProvider:
    return OllamaProvider(
        base_url=base_url,
        timeout_seconds=timeout_seconds,
        is_enabled=is_enabled,
        is_available=is_available,
        selected_model=selected_model,
        transport=transport,
    )


def _build_gemini_provider(
    *,
    api_key: str | None,
    base_url: str,
    timeout_seconds: float,
    is_enabled: bool,
    is_available: bool,
    selected_model: str | None,
    transport: httpx2.AsyncBaseTransport | None = None,
    **_extra: Any,
) -> AIProvider:
    return GeminiProvider(
        api_key=api_key,
        base_url=base_url,
        timeout_seconds=timeout_seconds,
        is_enabled=is_enabled,
        is_available=is_available,
        selected_model=selected_model,
        transport=transport,
    )


def build_default_ai_provider_registry() -> AIProviderRegistry:
    """Create the default registry with Ollama (primary local) and Gemini (free-tier cloud)."""
    registry = AIProviderRegistry()

    ollama_spec = PROVIDER_SPEC_BY_ID["ollama"]
    registry.register(
        AIProviderMetadata(
            provider_id=ollama_spec.provider_id,
            provider_name=ollama_spec.provider_name,
            provider_type=ollama_spec.provider_type,
            pricing_category=ollama_spec.pricing_category,
            requires_api_key=ollama_spec.requires_api_key,
            requires_payment_method=ollama_spec.requires_payment_method,
            requires_billing_account=ollama_spec.requires_billing_account,
            supports_streaming=ollama_spec.supports_streaming,
            supports_structured_output=ollama_spec.supports_structured_output,
            is_enabled=ollama_spec.default_enabled,
            free_tier_verified_at=ollama_spec.free_tier_verified_at,
            free_tier_notes=ollama_spec.free_tier_notes,
            credential_key=ollama_spec.credential_key,
            documentation_url=ollama_spec.documentation_url,
        ),
        _build_ollama_provider,
    )

    gemini_spec = PROVIDER_SPEC_BY_ID["gemini"]
    registry.register(
        AIProviderMetadata(
            provider_id=gemini_spec.provider_id,
            provider_name=gemini_spec.provider_name,
            provider_type=gemini_spec.provider_type,
            pricing_category=gemini_spec.pricing_category,
            requires_api_key=gemini_spec.requires_api_key,
            requires_payment_method=gemini_spec.requires_payment_method,
            requires_billing_account=gemini_spec.requires_billing_account,
            supports_streaming=gemini_spec.supports_streaming,
            supports_structured_output=gemini_spec.supports_structured_output,
            is_enabled=gemini_spec.default_enabled,
            free_tier_verified_at=gemini_spec.free_tier_verified_at,
            free_tier_notes=gemini_spec.free_tier_notes,
            credential_key=gemini_spec.credential_key,
            documentation_url=gemini_spec.documentation_url,
        ),
        _build_gemini_provider,
    )

    return registry
