"""Domain dataclasses and contracts for provider-independent AI integration."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from app.core.constants import (
    ProviderConnectionStatus,
    ProviderPricingCategory,
    ProviderType,
)
from app.utils.datetime_utils import utc_now

QUALIFYING_FREE_PRICING_CATEGORIES: frozenset[ProviderPricingCategory] = frozenset(
    {
        ProviderPricingCategory.FREE_LOCAL,
        ProviderPricingCategory.FREE_CLOUD_LIMITED,
    }
)


@dataclass(frozen=True)
class AIProviderMetadata:
    """Eligibility, capabilities, and classification metadata for an AI provider."""

    provider_id: str
    provider_name: str
    provider_type: ProviderType
    pricing_category: ProviderPricingCategory
    requires_api_key: bool
    requires_payment_method: bool
    requires_billing_account: bool
    supports_streaming: bool
    supports_structured_output: bool
    is_available: bool = False
    is_enabled: bool = True
    free_tier_verified_at: datetime | None = None
    free_tier_notes: str = ""
    credential_key: str | None = None
    documentation_url: str | None = None


@dataclass(frozen=True)
class AIModelInfo:
    """Normalized model descriptor exposed across providers."""

    id: str
    name: str
    provider_id: str
    description: str | None = None
    context_window: int | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    size_bytes: int | None = None
    is_free_tier_verified: bool = True
    supports_streaming: bool = True
    supports_structured_output: bool = True
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HardwareProfile:
    """Host CPU, RAM, and storage snapshot used for conservative local model advice."""

    total_ram_gb: float
    available_ram_gb: float
    disk_free_gb: float
    cpu_cores_logical: int
    tier: Literal["low_memory", "standard_memory", "high_memory"]


@dataclass(frozen=True)
class ModelRecommendation:
    """Recommended local model entry paired with explicit CLI install command."""

    model: str
    title: str
    min_ram_gb: float
    approximate_download_gb: float
    rationale: str
    install_command: str
    recommended_for_host: bool


@dataclass(frozen=True)
class AIConnectionTestResult:
    """Outcome of an actual connection probe against a configured AI provider."""

    provider_id: str
    success: bool
    status: ProviderConnectionStatus
    message: str
    latency_ms: float | None = None
    available_models_count: int = 0
    tested_at: datetime = field(default_factory=utc_now)
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AIChatMessage:
    """Provider-neutral conversation turn for text or chat inference."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class AIGenerationRequest:
    """Normalized text or structured generation request routed to a provider."""

    prompt: str | None = None
    system_prompt: str | None = None
    messages: tuple[AIChatMessage, ...] = ()
    model: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    timeout_seconds: float | None = None
    response_format: Literal["text", "json"] = "text"
    json_schema: dict[str, Any] | None = None
    stream: bool = False


@dataclass(frozen=True)
class AIUsageStats:
    """Normalized token usage counters when reported by a provider."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class AIGenerationResult:
    """Normalized non-streaming AI completion output."""

    provider_id: str
    model: str
    content: str
    structured_output: dict[str, Any] | list[Any] | None = None
    finish_reason: str | None = None
    usage: AIUsageStats = field(default_factory=AIUsageStats)
    latency_ms: float = 0.0
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AIStreamChunk:
    """Normalized incremental chunk produced during streaming generation."""

    provider_id: str
    model: str
    delta: str
    done: bool = False
    finish_reason: str | None = None
    usage: AIUsageStats | None = None


@dataclass(frozen=True)
class AIModelPullResult:
    """Result of an explicit user-confirmed local model download."""

    provider_id: str
    model: str
    status: str
    message: str
    completed: bool


@dataclass(frozen=True)
class AIModelPullProgress:
    """Incremental download progress frame reported while pulling a local model."""

    provider_id: str
    model: str
    status: str
    digest: str | None = None
    total_bytes: int | None = None
    completed_bytes: int | None = None
    percent: float = 0.0
    done: bool = False
    cancelled: bool = False
    error: str | None = None


@dataclass(frozen=True)
class AIModelDeleteResult:
    """Result of an explicit user-confirmed local model removal."""

    provider_id: str
    model: str
    deleted: bool
    message: str
