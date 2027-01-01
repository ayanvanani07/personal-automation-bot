"""Abstract AIProvider interface enforcing provider-independence and zero-cost policy."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from app.ai.exceptions import AIProviderError
from app.ai.models import (
    QUALIFYING_FREE_PRICING_CATEGORIES,
    AIConnectionTestResult,
    AIGenerationRequest,
    AIGenerationResult,
    AIModelDeleteResult,
    AIModelInfo,
    AIModelPullProgress,
    AIModelPullResult,
    AIProviderMetadata,
    AIStreamChunk,
)
from app.core.constants import AIErrorCode


class AIProvider(ABC):
    """Common provider contract decoupled from vendor HTTP formats and credentials."""

    @property
    @abstractmethod
    def metadata(self) -> AIProviderMetadata:
        """Return static and current eligibility metadata for this provider."""

    @property
    def provider_id(self) -> str:
        """Return the unique provider identifier."""
        return self.metadata.provider_id

    def ensure_free_tier_eligible(self) -> None:
        """Reject any provider violating the zero-cost policy before network calls run."""
        meta = self.metadata
        if not meta.is_enabled:
            raise AIProviderError(
                AIErrorCode.PROVIDER_DISABLED,
                f"Provider '{meta.provider_id}' is currently disabled.",
                provider_id=meta.provider_id,
            )
        if meta.pricing_category not in QUALIFYING_FREE_PRICING_CATEGORIES:
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Provider '{meta.provider_id}' has category '{meta.pricing_category.value}' "
                "which violates the zero-cost policy.",
                provider_id=meta.provider_id,
                details={"pricing_category": meta.pricing_category.value},
            )
        if meta.requires_payment_method or meta.requires_billing_account:
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Provider '{meta.provider_id}' requires payment or billing activation "
                "and is blocked by the zero-cost policy.",
                provider_id=meta.provider_id,
            )

    @abstractmethod
    async def test_connection(self) -> AIConnectionTestResult:
        """Verify real connectivity and return a live status report."""

    @abstractmethod
    async def list_models(self) -> list[AIModelInfo]:
        """Discover models currently available under this provider."""

    async def is_model_available(self, model_id: str) -> bool:
        """Check whether a specific model ID is currently available."""
        models = await self.list_models()
        normalized = model_id.removeprefix("models/").strip()
        return any(m.id == normalized or m.name == normalized for m in models)

    @abstractmethod
    async def get_model_details(self, model_id: str) -> AIModelInfo:
        """Retrieve detailed metadata for a specific model."""

    @abstractmethod
    async def generate(self, request: AIGenerationRequest) -> AIGenerationResult:
        """Generate a normalized text or structured response."""

    @abstractmethod
    def generate_stream(self, request: AIGenerationRequest) -> AsyncIterator[AIStreamChunk]:
        """Stream normalized response chunks incrementally."""

    async def pull_model(
        self,
        model_id: str,
        *,
        confirm_download: bool = False,
    ) -> AIModelPullResult:
        """Install a local model when explicitly confirmed by the user."""
        raise AIProviderError(
            AIErrorCode.UNSUPPORTED_CAPABILITY,
            f"Provider '{self.provider_id}' does not support local model downloads.",
            provider_id=self.provider_id,
            model_id=model_id,
        )

    async def pull_model_stream(
        self,
        model_id: str,
        *,
        confirm_download: bool = False,
    ) -> AsyncIterator[AIModelPullProgress]:
        """Stream incremental download progress for a local model when confirmed."""
        raise AIProviderError(
            AIErrorCode.UNSUPPORTED_CAPABILITY,
            f"Provider '{self.provider_id}' does not support streaming model downloads.",
            provider_id=self.provider_id,
            model_id=model_id,
        )
        yield  # pragma: no cover

    async def delete_model(
        self,
        model_id: str,
        *,
        confirm_delete: bool = False,
    ) -> AIModelDeleteResult:
        """Remove a local model from disk only when explicitly confirmed."""
        raise AIProviderError(
            AIErrorCode.UNSUPPORTED_CAPABILITY,
            f"Provider '{self.provider_id}' does not support deleting local models.",
            provider_id=self.provider_id,
            model_id=model_id,
        )

    def get_health_summary(self) -> dict[str, Any]:
        """Return safe non-secret summary attributes for health/status serialization."""
        meta = self.metadata
        return {
            "provider_id": meta.provider_id,
            "provider_name": meta.provider_name,
            "provider_type": meta.provider_type.value,
            "pricing_category": meta.pricing_category.value,
            "is_enabled": meta.is_enabled,
            "is_available": meta.is_available,
            "supports_streaming": meta.supports_streaming,
            "supports_structured_output": meta.supports_structured_output,
        }
