"""Pydantic v2 API schemas for Phase 4 AI providers, models, config, and testing."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import (
    ProviderConnectionStatus,
    ProviderPricingCategory,
    ProviderType,
)


class AIProviderStatusResponse(BaseModel):
    """Combined persisted and metadata summary for an AI provider (no secrets)."""

    model_config = ConfigDict(from_attributes=True)

    provider_id: str
    provider_name: str
    provider_type: ProviderType
    pricing_category: ProviderPricingCategory
    requires_api_key: bool
    requires_payment_method: bool
    requires_billing_account: bool
    supports_streaming: bool
    supports_structured_output: bool
    is_available: bool
    is_enabled: bool
    has_api_key: bool
    connection_status: ProviderConnectionStatus
    connection_message: str | None = None
    selected_model: str | None = None
    configuration: dict[str, Any] | None = None
    free_tier_verified_at: datetime | None = None
    free_tier_notes: str | None = None
    documentation_url: str | None = None
    last_tested_at: datetime | None = None
    last_connected_at: datetime | None = None
    last_error: str | None = None
    connect_timeout_seconds: float | None = None
    timeout_seconds: float | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    stream_by_default: bool | None = None
    selected_model_available: bool | None = None
    ollama_installed: bool | None = None
    rate_limit_state: str | None = None
    rate_limit_kind: str | None = None
    retry_after_seconds: float | None = None
    cooldown_until: datetime | None = None
    rate_limit_details: dict[str, Any] | None = None
    free_models_only: bool | None = None
    is_free_eligible: bool
    created_at: datetime
    updated_at: datetime


class AIProviderPatchRequest(BaseModel):
    """Request payload for updating provider enablement, URL/timeout config, or secret key."""

    is_enabled: bool | None = None
    selected_model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, min_length=4, max_length=300)
    connect_timeout_seconds: float | None = Field(default=None, ge=1.0, le=60.0)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=600.0)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=32768)
    stream_by_default: bool | None = None
    free_models_only: bool | None = None
    confirm_allow_paid_models: bool = False
    configuration: dict[str, Any] | None = None
    api_key: str | None = Field(default=None, min_length=6, max_length=512)
    clear_api_key: bool = False


class AIModelInfoResponse(BaseModel):
    """Serialized model entry returned from provider discovery."""

    id: str
    name: str
    provider_id: str
    description: str | None = None
    context_window: int | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    size_bytes: int | None = None
    is_free_tier_verified: bool
    supports_streaming: bool
    supports_structured_output: bool
    pricing_status: str | None = None
    is_available: bool = True
    is_selectable: bool = True
    details: dict[str, Any] = Field(default_factory=dict)


class HardwareProfileResponse(BaseModel):
    """Host RAM, CPU, and disk summary for local model sizing advice."""

    total_ram_gb: float
    available_ram_gb: float
    disk_free_gb: float
    cpu_cores_logical: int
    tier: Literal["low_memory", "standard_memory", "high_memory"]


class ModelRecommendationResponse(BaseModel):
    """Conservative local model recommendation entry."""

    model: str
    title: str
    min_ram_gb: float
    approximate_download_gb: float
    rationale: str
    install_command: str
    recommended_for_host: bool


class AIModelsListResponse(BaseModel):
    """Model discovery response with optional host hardware recommendations."""

    provider_id: str
    models: list[AIModelInfoResponse]
    selected_model: str | None = None
    selected_model_available: bool | None = None
    free_models_only: bool | None = None
    total_discovered_count: int | None = None
    excluded_models_count: int | None = None
    hardware: HardwareProfileResponse | None = None
    recommendations: list[ModelRecommendationResponse] = Field(default_factory=list)


class AIOllamaModelPullRequest(BaseModel):
    """Explicit user-confirmed local model download request."""

    model: str = Field(..., min_length=1, max_length=200)
    confirm_download: bool = Field(
        default=False,
        description="Must be true to authorize downloading a local Ollama model.",
    )


class AIOllamaModelPullResponse(BaseModel):
    """Result payload after attempting an explicit-consent local model pull."""

    provider_id: str
    model: str
    status: str
    message: str
    completed: bool


class AIOllamaPullJobResponse(BaseModel):
    """Tracked download job progress for an explicit-consent Ollama model pull."""

    pull_id: str
    provider_id: str
    model: str
    status: Literal["starting", "pulling", "verifying", "completed", "cancelled", "failed"]
    progress_message: str
    digest: str | None = None
    total_bytes: int | None = None
    completed_bytes: int | None = None
    percent: float = 0.0
    completed: bool = False
    cancelled: bool = False
    error: str | None = None
    started_at: datetime
    updated_at: datetime


class AIOllamaModelDeleteRequest(BaseModel):
    """Explicit user-confirmed local model removal request."""

    model: str = Field(..., min_length=1, max_length=200)
    confirm_delete: bool = Field(
        default=False,
        description="Must be true to authorize permanently deleting a local Ollama model.",
    )


class AIOllamaModelDeleteResponse(BaseModel):
    """Result payload after explicit user-confirmed local model deletion."""

    provider_id: str
    model: str
    deleted: bool
    message: str


class AIConnectionTestResponse(BaseModel):
    """Real connection test response returned by POST /providers/{id}/test-connection."""

    provider_id: str
    success: bool
    status: ProviderConnectionStatus
    message: str
    latency_ms: float | None = None
    available_models_count: int = 0
    tested_at: datetime
    details: dict[str, Any] = Field(default_factory=dict)


class AIConfigurationResponse(BaseModel):
    """Global AI selection, defaults, and zero-cost policy status."""

    selected_provider_id: str
    selected_model_id: str | None = None
    timeout_seconds: float
    temperature: float
    stream_by_default: bool
    allow_cloud_providers: bool
    cloud_fallback_enabled: bool = False
    cloud_fallback_provider_id: str | None = None
    zero_cost_policy_enforced: bool = True
    allow_paid_fallback: bool = False
    active_provider: AIProviderStatusResponse | None = None


class AIConfigurationUpdateRequest(BaseModel):
    """Validated update request for active provider selection and defaults."""

    selected_provider_id: str | None = Field(default=None, min_length=1, max_length=64)
    selected_model_id: str | None = Field(default=None, max_length=200)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=600.0)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    stream_by_default: bool | None = None
    allow_cloud_providers: bool | None = None
    cloud_fallback_enabled: bool | None = None
    cloud_fallback_provider_id: str | None = Field(default=None, max_length=64)

    @field_validator("selected_provider_id", "cloud_fallback_provider_id")
    @classmethod
    def _normalize_provider(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None


class AIChatTurnRequest(BaseModel):
    """Single message turn inside an inference test payload."""

    role: Literal["system", "user", "assistant"]
    content: str = Field(..., min_length=1, max_length=32000)


class AIGenerateRequest(BaseModel):
    """Test generation payload for POST /api/v1/ai/generate and /generate/stream."""

    prompt: str | None = Field(default=None, max_length=32000)
    system_prompt: str | None = Field(default=None, max_length=8000)
    messages: list[AIChatTurnRequest] = Field(default_factory=list, max_length=50)
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=200)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=16384)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=600.0)
    response_format: Literal["text", "json"] = "text"
    json_schema: dict[str, Any] | None = None


class AIUsageResponse(BaseModel):
    """Normalized usage counts."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class AIGenerateResponse(BaseModel):
    """Normalized unary generation response."""

    provider_id: str
    model: str
    content: str
    structured_output: dict[str, Any] | list[Any] | None = None
    finish_reason: str | None = None
    usage: AIUsageResponse
    latency_ms: float
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
