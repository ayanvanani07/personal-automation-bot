"""OpenRouter multi-model client enforcing strictly free ($0) models."""

from typing import Any

import httpx2

from app.ai.configuration import (
    OPENROUTER_DEFAULT_BASE_URL,
    OPENROUTER_DEFAULT_FREE_MODEL,
    OPENROUTER_PROVIDER_ID,
    is_openrouter_model_free_tier_verified,
)
from app.ai.providers.openai_compat import (
    OpenAICompatAdapterProfile,
    OpenAICompatClient,
)

OPENROUTER_ATTRIBUTION_HEADERS: dict[str, str] = {
    "HTTP-Referer": "https://github.com/ayanvanani07/personal-automation-bot",
    "X-Title": "Personal Automation Bot",
}


def _validate_openrouter_free_model(
    model_id: str,
    pricing: dict[str, Any] | None,
) -> tuple[bool, str | None]:
    if not is_openrouter_model_free_tier_verified(model_id, pricing):
        return (
            False,
            (
                f"OpenRouter model '{model_id}' is not a verified $0 free model (:free or openrouter/free) "
                "and is blocked under the zero-cost policy."
            ),
        )
    return True, None


OPENROUTER_PROFILE = OpenAICompatAdapterProfile(
    provider_id=OPENROUTER_PROVIDER_ID,
    display_label="OpenRouter (Free Models)",
    default_base_url=OPENROUTER_DEFAULT_BASE_URL,
    default_model=OPENROUTER_DEFAULT_FREE_MODEL,
    key_setup_hint="Save an OpenRouter API key (sk-or-v1-...) in Settings or use local Ollama.",
    model_validator=_validate_openrouter_free_model,
    extra_headers=OPENROUTER_ATTRIBUTION_HEADERS,
    paid_block_on_rejected_model=True,
)


class OpenRouterClient(OpenAICompatClient):
    """Async REST client for OpenRouter filtered strictly to zero-cost models."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = OPENROUTER_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            profile=OPENROUTER_PROFILE,
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )
