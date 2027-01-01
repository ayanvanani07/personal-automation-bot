"""OpenRouter multi-model AIProvider implementation."""

from __future__ import annotations

from typing import Any

import httpx2

from app.ai.configuration import (
    OPENROUTER_DEFAULT_BASE_URL,
    OPENROUTER_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    OPENROUTER_DEFAULT_FREE_MODEL,
    OPENROUTER_DEFAULT_INFERENCE_TIMEOUT_SECONDS,
    OPENROUTER_PROVIDER_ID,
)
from app.ai.models import AIModelInfo
from app.ai.providers.openai_compat import OpenAICompatProviderBase
from app.ai.providers.openrouter.client import OpenRouterClient


class OpenRouterProvider(OpenAICompatProviderBase):
    """Optional OpenRouter provider defaulting strictly to verified $0 free models."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = OPENROUTER_DEFAULT_BASE_URL,
        timeout_seconds: float = OPENROUTER_DEFAULT_INFERENCE_TIMEOUT_SECONDS,
        connect_timeout_seconds: float = OPENROUTER_DEFAULT_CONNECT_TIMEOUT_SECONDS,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        free_models_only: bool = True,
        cached_models: dict[str, dict[str, Any]] | None = None,
        catalog_fetched_at: str | None = None,
        is_enabled: bool = True,
        is_available: bool = False,
        selected_model: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        client = OpenRouterClient(
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            default_temperature=default_temperature,
            default_max_tokens=default_max_tokens,
            free_models_only=free_models_only,
            cached_models=cached_models,
            catalog_fetched_at=catalog_fetched_at,
            transport=transport,
        )
        super().__init__(
            provider_id=OPENROUTER_PROVIDER_ID,
            client=client,
            default_model=OPENROUTER_DEFAULT_FREE_MODEL,
            selected_model=selected_model,
            is_enabled=is_enabled,
            is_available=is_available,
        )
        self._openrouter_client = client

    async def list_catalog(
        self,
    ) -> tuple[list[AIModelInfo], list[AIModelInfo], dict[str, int]]:
        """Discover selectable and full OpenRouter catalog models with pricing status."""
        self.ensure_free_tier_eligible()
        return await self._openrouter_client.list_catalog()

    def export_catalog_cache(self) -> dict[str, dict[str, Any]]:
        """Export current parsed catalog entries for safe DB caching."""
        return self._openrouter_client.export_catalog_cache()
