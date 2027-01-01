"""Groq Free Tier AI provider client."""

from typing import Any

import httpx2

from app.ai.configuration import (
    GROQ_DEFAULT_BASE_URL,
    GROQ_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    GROQ_DEFAULT_INFERENCE_TIMEOUT_SECONDS,
    GROQ_PROVIDER_ID,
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
            f"Groq model '{model_id}' is an audio, speech, or guardrail utility model incompatible with chat inference.",
        )
    return True, None


GROQ_PROFILE = OpenAICompatAdapterProfile(
    provider_id=GROQ_PROVIDER_ID,
    display_label="Groq Free Tier",
    default_base_url=GROQ_DEFAULT_BASE_URL,
    default_model="openai/gpt-oss-20b",
    key_setup_hint="Save a Groq Console API key (gsk_...) in Settings or use local Ollama.",
    model_validator=_validate_groq_model,
    paid_block_on_rejected_model=False,
    require_https_or_loopback=True,
    max_rate_limit_retries=2,
    retry_backoff_base_seconds=0.15,
    max_retry_wait_seconds=6.0,
    default_tier_note=(
        "Groq free developer tier model subject to per-model RPM, RPD, TPM (~8,000+), "
        "and TPD quotas (check https://console.groq.com/settings/limits)."
    ),
)


class GroqClient(OpenAICompatClient):
    """Async REST client authenticating against Groq's OpenAI-compatible inference API."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = GROQ_DEFAULT_BASE_URL,
        timeout_seconds: float = GROQ_DEFAULT_INFERENCE_TIMEOUT_SECONDS,
        connect_timeout_seconds: float = GROQ_DEFAULT_CONNECT_TIMEOUT_SECONDS,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            profile=GROQ_PROFILE,
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            default_temperature=default_temperature,
            default_max_tokens=default_max_tokens,
            transport=transport,
        )
