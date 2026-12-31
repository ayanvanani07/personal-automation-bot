"""Groq Free Tier AIProvider implementation."""

import httpx2

from app.ai.configuration import (
    GROQ_DEFAULT_BASE_URL,
    GROQ_PROVIDER_ID,
    PROVIDER_DEFAULT_MODELS,
)
from app.ai.providers.groq.client import GroqClient
from app.ai.providers.openai_compat import OpenAICompatProviderBase


class GroqProvider(OpenAICompatProviderBase):
    """Optional GroqCloud free developer tier provider using OpenAI-compatible chat completions."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = GROQ_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        is_enabled: bool = True,
        is_available: bool = False,
        selected_model: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        client = GroqClient(
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )
        super().__init__(
            provider_id=GROQ_PROVIDER_ID,
            client=client,
            default_model=str(PROVIDER_DEFAULT_MODELS[GROQ_PROVIDER_ID] or "llama-3.1-8b-instant"),
            selected_model=selected_model,
            is_enabled=is_enabled,
            is_available=is_available,
        )
