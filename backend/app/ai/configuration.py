"""AI configuration constants, verified free-tier rules, and safe config checks."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from app.core.constants import (
    SENSITIVE_KEY_MARKERS,
    ProviderPricingCategory,
    ProviderType,
)
from app.core.exceptions import DomainValidationError

OLLAMA_PROVIDER_ID = "ollama"
GEMINI_PROVIDER_ID = "gemini"

OLLAMA_DEFAULT_BASE_URL = "http://localhost:11434"
GEMINI_DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_CREDENTIAL_KEY = "ai.gemini.api_key"

AI_SETTING_SELECTED_PROVIDER = "ai.selected_provider"
AI_SETTING_SELECTED_MODEL = "ai.selected_model"
AI_SETTING_TIMEOUT_SECONDS = "ai.timeout_seconds"
AI_SETTING_TEMPERATURE = "ai.temperature"
AI_SETTING_STREAM_BY_DEFAULT = "ai.stream_by_default"
AI_SETTING_ALLOW_CLOUD = "ai.allow_cloud_providers"

# Official verification timestamp against docs.ollama.com and ai.google.dev/gemini-api/docs/pricing
FREE_TIER_VERIFICATION_TIMESTAMP = datetime(2026, 12, 30, 0, 0, tzinfo=UTC)

# Explicitly verified Gemini Developer API free-tier model identifiers & flash-lite/flash families.
# Paid-only tiers (pro, ultra, imagen, veo, specialized image/live endpoints) are excluded.
GEMINI_VERIFIED_FREE_MODELS: dict[str, str] = {
    "gemini-2.5-flash": "Balanced free-tier multimodal model subject to AI Studio RPM/TPM/RPD limits.",
    "gemini-2.5-flash-lite": "Lightweight low-latency free-tier model with generous free limits.",
    "gemini-2.0-flash": "Fast general-purpose free-tier Flash model.",
    "gemini-2.0-flash-001": "Pinned Gemini 2.0 Flash free-tier release.",
    "gemini-2.0-flash-lite": "Lightweight Gemini 2.0 Flash-Lite free-tier model.",
    "gemini-2.0-flash-lite-001": "Pinned Gemini 2.0 Flash-Lite free-tier release.",
    "gemini-3.5-flash-lite": "Lightweight Gemini 3.5 Flash-Lite free-tier model.",
    "gemini-helium": "Lightweight Gemini Helium free-tier model.",
}

GEMINI_PAID_OR_EXCLUDED_MARKERS: tuple[str, ...] = (
    "pro",
    "ultra",
    "neon",
    "carbon",
    "imagen",
    "veo",
    "-image",
    "tts",
    "audio",
    "live",
    "embedding",
    "aqa",
    "bison",
    "gecko",
    "learnlm",
)


@dataclass(frozen=True)
class DefaultProviderSpec:
    """Static definition seeded for built-in zero-cost-compliant AI providers."""

    provider_id: str
    provider_name: str
    provider_type: ProviderType
    pricing_category: ProviderPricingCategory
    requires_api_key: bool
    requires_payment_method: bool
    requires_billing_account: bool
    supports_streaming: bool
    supports_structured_output: bool
    default_enabled: bool
    free_tier_verified_at: datetime
    free_tier_notes: str
    credential_key: str | None = None
    documentation_url: str | None = None


DEFAULT_PROVIDER_SPECS: tuple[DefaultProviderSpec, ...] = (
    DefaultProviderSpec(
        provider_id=OLLAMA_PROVIDER_ID,
        provider_name="Ollama (Local AI)",
        provider_type=ProviderType.LOCAL,
        pricing_category=ProviderPricingCategory.FREE_LOCAL,
        requires_api_key=False,
        requires_payment_method=False,
        requires_billing_account=False,
        supports_streaming=True,
        supports_structured_output=True,
        default_enabled=True,
        free_tier_verified_at=FREE_TIER_VERIFICATION_TIMESTAMP,
        free_tier_notes=(
            "Runs locally with zero API fees, credits, or subscriptions. "
            "Requires local CPU/RAM, electricity, and disk storage for installed models. "
            "Cloud-proxied Ollama models are disabled."
        ),
        credential_key=None,
        documentation_url="https://docs.ollama.com/",
    ),
    DefaultProviderSpec(
        provider_id=GEMINI_PROVIDER_ID,
        provider_name="Google Gemini (Free Tier)",
        provider_type=ProviderType.CLOUD,
        pricing_category=ProviderPricingCategory.FREE_CLOUD_LIMITED,
        requires_api_key=True,
        requires_payment_method=False,
        requires_billing_account=False,
        supports_streaming=True,
        supports_structured_output=True,
        default_enabled=True,
        free_tier_verified_at=FREE_TIER_VERIFICATION_TIMESTAMP,
        free_tier_notes=(
            "Optional Google AI Studio free-tier access limited to verified Flash / Flash-Lite "
            "models under strict RPM, TPM, and RPD quotas. Availability, quotas, and data usage "
            "terms are subject to Google's current Free Tier policy. Paid/Pro models are blocked."
        ),
        credential_key=GEMINI_CREDENTIAL_KEY,
        documentation_url="https://ai.google.dev/gemini-api/docs/pricing",
    ),
)

PROVIDER_SPEC_BY_ID: dict[str, DefaultProviderSpec] = {
    spec.provider_id: spec for spec in DEFAULT_PROVIDER_SPECS
}


def validate_http_base_url(raw_url: str, *, field_name: str = "base_url") -> str:
    """Validate and normalize an HTTP/HTTPS service URL without embedded credentials."""
    stripped = raw_url.strip().rstrip("/")
    parsed = urlparse(stripped)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise DomainValidationError(
            f"Invalid {field_name}: must be an http:// or https:// URL.",
            details={field_name: raw_url},
        )
    if parsed.username or parsed.password:
        raise DomainValidationError(
            f"Embedded credentials in {field_name} URL are not permitted.",
            details={field_name: parsed.netloc},
        )
    return stripped


def assert_safe_provider_configuration(config: dict[str, Any] | None) -> dict[str, Any] | None:
    """Reject credential-like keys or secret values before persisting provider config JSON."""
    if config is None:
        return None
    for raw_key, raw_value in config.items():
        key_str = str(raw_key).lower()
        if any(marker in key_str for marker in SENSITIVE_KEY_MARKERS):
            raise DomainValidationError(
                "API keys and secrets cannot be persisted in provider configuration; "
                "use the encrypted credential vault.",
                details={"key": str(raw_key)},
            )
        if isinstance(raw_value, str) and raw_value.strip().startswith("AIza"):
            raise DomainValidationError(
                "Plaintext API keys cannot be persisted in provider configuration.",
                details={"key": str(raw_key)},
            )
    return dict(config)


def is_ollama_local_model_tag(model_name: str) -> bool:
    """Reject remote Ollama cloud model tags so local-only inference is guaranteed."""
    normalized = model_name.strip().lower()
    if not normalized:
        return False
    return not (normalized.endswith((":cloud", "-cloud")) or ":cloud-" in normalized)


def is_gemini_model_free_tier_verified(
    model_id: str,
    supported_methods: list[str] | tuple[str, ...] | None = None,
) -> bool:
    """Verify a Gemini model is on the curated Free Tier allowlist and supports generateContent."""
    normalized = model_id.removeprefix("models/").strip().lower()
    if not normalized:
        return False

    if supported_methods is not None and "generateContent" not in supported_methods:
        return False

    if any(marker in normalized for marker in GEMINI_PAID_OR_EXCLUDED_MARKERS):
        return False

    if normalized in GEMINI_VERIFIED_FREE_MODELS:
        return True

    # Allow dated/pinned free flash variants (e.g. gemini-2.5-flash-preview-05-20 or -lite)
    return normalized.startswith(
        (
            "gemini-2.5-flash",
            "gemini-2.0-flash",
            "gemini-3.5-flash-lite",
        )
    )
