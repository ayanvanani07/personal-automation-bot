"""OpenRouter multi-model free-tier AIProvider implementation."""

import httpx2

from app.ai.configuration import (
    OPENROUTER_DEFAULT_BASE_URL,
    OPENROUTER_DEFAULT_FREE_MODEL,
    OPENROUTER_PROVIDER_ID,
)
from app.ai.providers.openai_compat import OpenAICompatProviderBase
from app.ai.providers.openrouter.client import OpenRouterClient


class OpenRouterProvider(OpenAICompatProviderBase):
    """Optional OpenRouter provider restricted strictly to verified zero-cost models."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = OPENROUTER_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        is_enabled: bool = True,
        is_available: bool = False,
        selected_model: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        client = OpenRouterClient(
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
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
