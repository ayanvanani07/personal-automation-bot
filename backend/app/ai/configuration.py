"""AI configuration constants, verified free-tier rules, and safe config checks."""

import ipaddress
import math
import re
import socket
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
GROQ_PROVIDER_ID = "groq"
OPENROUTER_PROVIDER_ID = "openrouter"

OLLAMA_DEFAULT_BASE_URL = "http://127.0.0.1:11434"
OLLAMA_DEFAULT_CONNECT_TIMEOUT_SECONDS = 10.0
OLLAMA_DEFAULT_INFERENCE_TIMEOUT_SECONDS = 60.0
OLLAMA_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
OLLAMA_MAX_STREAM_CHARS = 1_000_000
OLLAMA_WINDOWS_DOWNLOAD_URL = "https://ollama.com/download/windows"
GEMINI_DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_DEFAULT_CONNECT_TIMEOUT_SECONDS = 10.0
GEMINI_DEFAULT_INFERENCE_TIMEOUT_SECONDS = 60.0
GEMINI_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
GEMINI_MAX_STREAM_CHARS = 1_000_000
GEMINI_API_DOCS_URL = "https://ai.google.dev/gemini-api/docs"
GEMINI_AI_STUDIO_URL = "https://aistudio.google.com/"
GROQ_DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_DEFAULT_CONNECT_TIMEOUT_SECONDS = 10.0
GROQ_DEFAULT_INFERENCE_TIMEOUT_SECONDS = 60.0
GROQ_DOCS_RATE_LIMITS_URL = "https://console.groq.com/docs/rate-limits"
OPENAI_COMPAT_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
OPENAI_COMPAT_MAX_STREAM_CHARS = 1_000_000
OPENROUTER_DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_DEFAULT_CONNECT_TIMEOUT_SECONDS = 15.0
OPENROUTER_DEFAULT_INFERENCE_TIMEOUT_SECONDS = 60.0
OPENROUTER_API_DOCS_URL = "https://openrouter.ai/docs/quickstart"
OPENROUTER_PRICING_STATUS_FREE = "free_verified"
OPENROUTER_PRICING_STATUS_PAID = "paid"
OPENROUTER_PRICING_STATUS_UNVERIFIED = "pricing_unavailable"
OPENROUTER_CATALOG_CACHE_TTL_SECONDS = 300.0

PROVIDER_DEFAULT_BASE_URLS: dict[str, str] = {
    OLLAMA_PROVIDER_ID: OLLAMA_DEFAULT_BASE_URL,
    GEMINI_PROVIDER_ID: GEMINI_DEFAULT_BASE_URL,
    GROQ_PROVIDER_ID: GROQ_DEFAULT_BASE_URL,
    OPENROUTER_PROVIDER_ID: OPENROUTER_DEFAULT_BASE_URL,
}

PROVIDER_DEFAULT_MODELS: dict[str, str | None] = {
    OLLAMA_PROVIDER_ID: None,
    GEMINI_PROVIDER_ID: None,
    GROQ_PROVIDER_ID: None,
    OPENROUTER_PROVIDER_ID: "openrouter/free",
}

GEMINI_CREDENTIAL_KEY = "ai.gemini.api_key"
GROQ_CREDENTIAL_KEY = "ai.groq.api_key"
OPENROUTER_CREDENTIAL_KEY = "ai.openrouter.api_key"

AI_SETTING_SELECTED_PROVIDER = "ai.selected_provider"
AI_SETTING_SELECTED_MODEL = "ai.selected_model"
AI_SETTING_TIMEOUT_SECONDS = "ai.timeout_seconds"
AI_SETTING_TEMPERATURE = "ai.temperature"
AI_SETTING_STREAM_BY_DEFAULT = "ai.stream_by_default"
AI_SETTING_ALLOW_CLOUD = "ai.allow_cloud_providers"
AI_SETTING_CLOUD_FALLBACK_ENABLED = "ai.cloud_fallback_enabled"
AI_SETTING_CLOUD_FALLBACK_PROVIDER = "ai.cloud_fallback_provider_id"

INTERNAL_PROVIDER_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        "last_connected_at",
        "last_error",
        "last_error_at",
        "installed_models",
        "ollama_installed",
        "rate_limit_state",
        "rate_limit_kind",
        "retry_after_seconds",
        "cooldown_until",
        "rate_limit_details",
        "openrouter_models_catalog",
        "openrouter_catalog_fetched_at",
        "user_disconnected",
        "state_revision",
    }
)

# Official verification timestamp against docs.ollama.com and ai.google.dev/gemini-api/docs/pricing
FREE_TIER_VERIFICATION_TIMESTAMP = datetime(2026, 12, 30, 0, 0, tzinfo=UTC)

# Known Free Tier Gemini Flash / Flash-Lite / Hydrogen model notes (augmented dynamically via GET /v1beta/models).
# Paid-only tiers (pro, ultra, neon, carbon, imagen, veo, audio/live, embedding) are excluded.
GEMINI_VERIFIED_FREE_MODELS: dict[str, str] = {
    "gemini-4-hydrogen": "Lightweight free-tier Gemini Hydrogen model (subject to AI Studio RPM/TPM/RPD caps).",
    "gemini-3.8-flash": "High-efficiency Gemini 3.8 Flash model subject to free-tier limits.",
    "gemini-3.6-flash": "Balanced Gemini 3.6 Flash free-tier model.",
    "gemini-3-flash-preview": "Preview Gemini 3 Flash free-tier model.",
    "gemini-3.5-flash-lite": "Lightweight Gemini 3.5 Flash-Lite free-tier model.",
    "gemini-3.1-flash-lite": "Lightweight Gemini 3.1 Flash-Lite free-tier model.",
    "gemini-2.5-flash": "Balanced free-tier multimodal model subject to AI Studio RPM/TPM/RPD limits.",
    "gemini-2.5-flash-lite": "Lightweight low-latency free-tier model with generous free limits.",
    "gemini-2.0-flash": "Fast general-purpose Gemini 2.0 Flash free-tier model.",
    "gemini-2.0-flash-001": "Pinned Gemini 2.0 Flash free-tier release.",
    "gemini-2.0-flash-lite": "Lightweight Gemini 2.0 Flash-Lite free-tier model.",
    "gemini-2.0-flash-lite-001": "Pinned Gemini 2.0 Flash-Lite free-tier release.",
    "gemini-helium": "Lightweight Gemini Helium free-tier model.",
}

GEMINI_DEPRECATED_PREFIXES: tuple[str, ...] = (
    "gemini-1.0",
    "gemini-1.5",
)

_GEMINI_FREE_FLASH_FAMILY_RE = re.compile(
    r"^gemini-(2|3|4)(\.\d+)?-(flash(-lite)?|hydrogen)([.-].*)?$"
)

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

GROQ_EXCLUDED_NON_CHAT_MARKERS: tuple[str, ...] = (
    "whisper",
    "distil-whisper",
    "playai-tts",
    "orpheus",
    "prompt-guard",
    "llama-guard",
    "safeguard",
)

OPENROUTER_DEFAULT_FREE_MODEL = "openrouter/free"

RAW_API_KEY_PREFIXES: tuple[str, ...] = (
    "AIza",
    "gsk_",
    "sk-or-",
    "sk-",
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
    DefaultProviderSpec(
        provider_id=GROQ_PROVIDER_ID,
        provider_name="Groq (Free Tier)",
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
            "Optional GroqCloud free developer tier via OpenAI-compatible API without credit card "
            "requirements. Subject to organization-level RPM, RPD, TPM (~8,000 TPM on standard free "
            "chat endpoints), and TPD quotas."
        ),
        credential_key=GROQ_CREDENTIAL_KEY,
        documentation_url="https://console.groq.com/docs/overview",
    ),
    DefaultProviderSpec(
        provider_id=OPENROUTER_PROVIDER_ID,
        provider_name="OpenRouter (Free Models)",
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
            "Optional OpenRouter multi-model gateway strictly filtered to verified zero-cost "
            "(:free and openrouter/free) models. Paid models (prompt or completion price > 0) are "
            "blocked under the zero-cost policy. Free-tier rate limits apply."
        ),
        credential_key=OPENROUTER_CREDENTIAL_KEY,
        documentation_url="https://openrouter.ai/docs/quickstart",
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


def _is_loopback_ip(ip_text: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    unwrapped = getattr(ip_obj, "ipv4_mapped", None) or ip_obj
    return bool(unwrapped.is_loopback)


def validate_https_or_loopback_base_url(
    raw_url: str,
    *,
    field_name: str = "base_url",
) -> str:
    """Validate a cloud provider base URL requiring HTTPS for remote hosts (loopback HTTP allowed in tests)."""
    normalized = validate_http_base_url(raw_url, field_name=field_name)
    parsed = urlparse(normalized)
    if parsed.query or parsed.fragment:
        raise DomainValidationError(
            f"Invalid {field_name}: query and fragment components are not permitted.",
            details={field_name: normalized},
        )
    host = (parsed.hostname or "").strip().lower()
    is_loopback = host == "localhost" or _is_loopback_ip(host)
    if parsed.scheme != "https" and not is_loopback:
        raise DomainValidationError(
            f"Blocked {field_name}: remote cloud endpoints must use https://.",
            details={field_name: normalized},
        )
    return normalized


def validate_gemini_base_url(
    raw_url: str,
    *,
    field_name: str = "gemini_base_url",
) -> str:
    """Validate Google Gemini endpoint URL requiring HTTPS for remote hosts."""
    return validate_https_or_loopback_base_url(raw_url, field_name=field_name)


def validate_groq_base_url(
    raw_url: str,
    *,
    field_name: str = "groq_base_url",
) -> str:
    """Validate Groq API endpoint URL requiring HTTPS for remote hosts."""
    return validate_https_or_loopback_base_url(raw_url, field_name=field_name)


def validate_openrouter_base_url(
    raw_url: str,
    *,
    field_name: str = "openrouter_base_url",
) -> str:
    """Validate OpenRouter API endpoint URL requiring HTTPS for remote hosts."""
    return validate_https_or_loopback_base_url(raw_url, field_name=field_name)


def validate_ollama_base_url(
    raw_url: str,
    *,
    field_name: str = "ollama_base_url",
) -> str:
    """Validate an Ollama base URL strictly confined to local loopback addresses (SSRF guard)."""
    normalized = validate_http_base_url(raw_url, field_name=field_name)
    parsed = urlparse(normalized)
    if parsed.query or parsed.fragment or parsed.path not in {"", "/"}:
        raise DomainValidationError(
            f"Invalid {field_name}: path, query, and fragment components are not allowed.",
            details={field_name: normalized},
        )

    try:
        _ = parsed.port
    except ValueError as exc:
        raise DomainValidationError(
            f"Invalid {field_name}: port must be a valid integer between 1 and 65535.",
            details={field_name: normalized},
        ) from exc

    raw_host = parsed.hostname
    if not raw_host:
        raise DomainValidationError(
            f"Invalid {field_name}: missing hostname.",
            details={field_name: normalized},
        )
    host = raw_host.strip().lower().rstrip(".")
    if host.endswith((".local", ".internal")):
        raise DomainValidationError(
            f"Blocked {field_name}: '{host}' is not permitted; use http://127.0.0.1:11434 or http://localhost:11434.",
            details={field_name: normalized},
        )

    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if not _is_loopback_ip(str(ip_obj)):
            raise DomainValidationError(
                f"Blocked {field_name} by SSRF policy: Ollama endpoint must use a loopback address "
                "(127.0.0.1, localhost, or ::1).",
                details={field_name: normalized},
            )
        return normalized

    if host != "localhost":
        raise DomainValidationError(
            f"Blocked {field_name} by SSRF policy: remote host '{host}' is not allowed. "
            "Use local loopback (http://127.0.0.1:11434 or http://localhost:11434).",
            details={field_name: normalized},
        )

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        resolved = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise DomainValidationError(
            f"Unable to resolve local Ollama host '{host}'. Use http://127.0.0.1:11434.",
            details={field_name: normalized},
        ) from exc

    if not resolved:
        raise DomainValidationError(
            f"No loopback address resolved for '{host}'. Use http://127.0.0.1:11434.",
            details={field_name: normalized},
        )
    for info in resolved:
        ip_addr = str(info[4][0]).split("%", 1)[0]
        if not _is_loopback_ip(ip_addr):
            raise DomainValidationError(
                f"Blocked {field_name} by SSRF policy: '{host}' resolved to non-loopback IP '{ip_addr}'.",
                details={field_name: normalized},
            )
    return normalized


def assert_safe_provider_configuration(config: dict[str, Any] | None) -> dict[str, Any] | None:
    """Reject credential-like keys, secret tokens, or reserved telemetry keys before persisting JSON."""
    if config is None:
        return None
    sanitized: dict[str, Any] = {}
    for raw_key, raw_value in config.items():
        key_str = str(raw_key).lower()
        key_header_norm = key_str.replace("-", "_")
        if any(marker in key_str for marker in SENSITIVE_KEY_MARKERS):
            raise DomainValidationError(
                "API keys and secrets cannot be persisted in provider configuration; "
                "use the encrypted credential vault.",
                details={"key": str(raw_key)},
            )
        if key_header_norm in {"extra_headers", "headers", "http_referer", "x_title", "x_openrouter_title"}:
            raise DomainValidationError(
                "Custom HTTP or attribution headers cannot be injected via provider configuration.",
                details={"key": str(raw_key)},
            )
        if isinstance(raw_value, str) and raw_value.strip().startswith(RAW_API_KEY_PREFIXES):
            raise DomainValidationError(
                "Plaintext API keys cannot be persisted in provider configuration.",
                details={"key": str(raw_key)},
            )
        if str(raw_key) in INTERNAL_PROVIDER_CONFIG_KEYS:
            continue
        sanitized[str(raw_key)] = raw_value
    return sanitized


def is_ollama_local_model_tag(model_name: str) -> bool:
    """Reject remote Ollama cloud model tags so local-only inference is guaranteed."""
    normalized = model_name.strip().lower()
    if not normalized:
        return False
    return not (normalized.endswith((":cloud", "-cloud")) or ":cloud-" in normalized)


def classify_gemini_model_tier(
    model_id: str,
    supported_methods: list[str] | tuple[str, ...] | None = None,
    description: str | None = None,
) -> str:
    """Classify a Gemini model into 'free_tier_eligible', 'deprecated_or_unavailable', or 'paid_or_excluded'."""
    normalized = model_id.removeprefix("models/").strip().lower()
    if not normalized:
        return "deprecated_or_unavailable"

    if any(marker in normalized for marker in GEMINI_PAID_OR_EXCLUDED_MARKERS):
        return "paid_or_excluded"

    if normalized.startswith(GEMINI_DEPRECATED_PREFIXES):
        return "deprecated_or_unavailable"

    desc_lower = (description or "").lower()
    if any(marker in desc_lower for marker in ("deprecated", "discontinued", "will be shut down", "retired")):
        return "deprecated_or_unavailable"

    if supported_methods is not None and "generateContent" not in supported_methods:
        return "deprecated_or_unavailable"

    if normalized in GEMINI_VERIFIED_FREE_MODELS or _GEMINI_FREE_FLASH_FAMILY_RE.match(normalized):
        return "free_tier_eligible"

    return "paid_or_excluded"


def is_gemini_model_free_tier_verified(
    model_id: str,
    supported_methods: list[str] | tuple[str, ...] | None = None,
    description: str | None = None,
) -> bool:
    """Verify a Gemini model is on the curated Free Tier allowlist and supports generateContent."""
    return (
        classify_gemini_model_tier(
            model_id,
            supported_methods=supported_methods,
            description=description,
        )
        == "free_tier_eligible"
    )


def is_groq_chat_model(model_id: str) -> bool:
    """Verify a Groq model identifier represents a chat/text completion model rather than audio-only."""
    normalized = model_id.strip().lower()
    if not normalized:
        return False
    return not any(marker in normalized for marker in GROQ_EXCLUDED_NON_CHAT_MARKERS)


def classify_openrouter_model_pricing(
    model_id: str,
    pricing: dict[str, Any] | None,
) -> tuple[str, str | None]:
    """Classify an OpenRouter model strictly from explicit API pricing metadata.

    Never infers zero cost from model IDs or names containing 'free'. Missing,
    incomplete, negative/dynamic (-1), or non-numeric pricing is rejected as
    'pricing_unavailable'.
    """
    _ = model_id
    if not isinstance(pricing, dict) or not pricing:
        return (
            OPENROUTER_PRICING_STATUS_UNVERIFIED,
            "Pricing metadata is missing; model cannot be verified as free.",
        )

    for required_key in ("prompt", "completion"):
        raw_req = pricing.get(required_key)
        if raw_req is None or isinstance(raw_req, bool):
            return (
                OPENROUTER_PRICING_STATUS_UNVERIFIED,
                f"Pricing field '{required_key}' is missing; model cannot be verified as free.",
            )
        if isinstance(raw_req, str) and not raw_req.strip():
            return (
                OPENROUTER_PRICING_STATUS_UNVERIFIED,
                f"Pricing field '{required_key}' is blank; model cannot be verified as free.",
            )

    for key, raw_price in pricing.items():
        if str(key).strip().lower() == "discount":
            continue
        if raw_price is None:
            continue
        if isinstance(raw_price, str) and not raw_price.strip():
            continue
        if isinstance(raw_price, bool):
            return (
                OPENROUTER_PRICING_STATUS_UNVERIFIED,
                f"Pricing field '{key}' has ambiguous boolean value; model cannot be verified as free.",
            )
        try:
            numeric = float(raw_price)
        except (TypeError, ValueError):
            return (
                OPENROUTER_PRICING_STATUS_UNVERIFIED,
                f"Pricing field '{key}' is non-numeric; model cannot be verified as free.",
            )
        if not math.isfinite(numeric) or numeric < 0.0:
            return (
                OPENROUTER_PRICING_STATUS_UNVERIFIED,
                f"Pricing field '{key}' uses dynamic or negative sentinel pricing ({raw_price}); model cannot be verified as free.",
            )
        if numeric > 0.0:
            return (
                OPENROUTER_PRICING_STATUS_PAID,
                f"Model charges non-zero API pricing ({key}={raw_price}) and requires OpenRouter credits.",
            )

    return OPENROUTER_PRICING_STATUS_FREE, None


def format_openrouter_pricing_summary(
    pricing_status: str,
    pricing: dict[str, Any] | None,
) -> str:
    """Format a clear human-readable price summary without guessing missing values."""
    if pricing_status == OPENROUTER_PRICING_STATUS_FREE:
        return "$0 prompt / $0 completion (verified free)"
    if pricing_status == OPENROUTER_PRICING_STATUS_PAID and isinstance(pricing, dict):
        def _fmt_per_million(val: object) -> str:
            try:
                per_m = float(val) * 1_000_000  # type: ignore[arg-type]
                return f"${per_m:.4g}/1M"
            except (TypeError, ValueError):
                return str(val)

        prompt_s = _fmt_per_million(pricing.get("prompt", "?"))
        comp_s = _fmt_per_million(pricing.get("completion", "?"))
        extra = ""
        req_val = pricing.get("request")
        try:
            if req_val is not None and float(req_val) > 0:
                extra = f" · ${float(req_val):g}/req"
        except (TypeError, ValueError):
            pass
        return f"Paid · {prompt_s} in / {comp_s} out{extra}"
    return "Pricing unavailable (unverified)"


def is_openrouter_model_free_tier_verified(
    model_id: str,
    pricing: dict[str, Any] | None = None,
) -> bool:
    """Verify an OpenRouter model is strictly free ($0) under zero-cost policy."""
    normalized = model_id.strip().lower()
    if not normalized:
        return False
    if pricing is not None:
        status, _ = classify_openrouter_model_pricing(normalized, pricing)
        return status == OPENROUTER_PRICING_STATUS_FREE
    # Without explicit pricing metadata, only OpenRouter's dedicated free auto-router
    # is permitted prior to catalog discovery; all other IDs (even *:free) require
    # verified pricing metadata from /api/v1/models.
    return normalized == OPENROUTER_DEFAULT_FREE_MODEL
