"""Groq Free Tier AI provider client."""

from typing import Any

import httpx2

from app.ai.configuration import (
    GROQ_DEFAULT_BASE_URL,
    GROQ_PROVIDER_ID,
    PROVIDER_DEFAULT_MODELS,
    is_groq_chat_model,
)
from app.ai.providers.openai_compat import (
    OpenAICompatAdapterProfile,
    OpenAICompatClient,
)


def _validate_groq_model(model_id: str, _pricing: dict[str, Any] | None) -> tuple[bool, str | None]:
    if not is_groq_chat_model(model_id):
        return (
            False,
            f"Groq model '{model_id}' is an audio/speech endpoint incompatible with chat inference.",
        )
    return True, None


GROQ_PROFILE = OpenAICompatAdapterProfile(
    provider_id=GROQ_PROVIDER_ID,
    display_label="Groq Free Tier",
    default_base_url=GROQ_DEFAULT_BASE_URL,
    default_model=str(PROVIDER_DEFAULT_MODELS[GROQ_PROVIDER_ID] or "llama-3.1-8b-instant"),
    key_setup_hint="Save a Groq Console API key (gsk_...) in Settings or use local Ollama.",
    model_validator=_validate_groq_model,
    paid_block_on_rejected_model=False,
)


class GroqClient(OpenAICompatClient):
    """Async REST client authenticating against Groq's OpenAI-compatible inference API."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = GROQ_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            profile=GROQ_PROFILE,
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )
