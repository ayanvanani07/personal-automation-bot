"""Ollama AIProvider implementation enforcing zero-cost local execution."""

from collections.abc import AsyncIterator

import httpx2

from app.ai.base import AIProvider
from app.ai.configuration import (
    OLLAMA_DEFAULT_BASE_URL,
    OLLAMA_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    PROVIDER_SPEC_BY_ID,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import (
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
from app.ai.providers.ollama.client import OllamaClient
from app.core.constants import AIErrorCode


class OllamaProvider(AIProvider):
    """Local Ollama AI provider requiring no API keys, credits, or billing accounts."""

    def __init__(
        self,
        *,
        base_url: str = OLLAMA_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        connect_timeout_seconds: float = OLLAMA_DEFAULT_CONNECT_TIMEOUT_SECONDS,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        is_enabled: bool = True,
        is_available: bool = False,
        selected_model: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        spec = PROVIDER_SPEC_BY_ID["ollama"]
        self._metadata = AIProviderMetadata(
            provider_id=spec.provider_id,
            provider_name=spec.provider_name,
            provider_type=spec.provider_type,
            pricing_category=spec.pricing_category,
            requires_api_key=spec.requires_api_key,
            requires_payment_method=spec.requires_payment_method,
            requires_billing_account=spec.requires_billing_account,
            supports_streaming=spec.supports_streaming,
            supports_structured_output=spec.supports_structured_output,
            is_available=is_available,
            is_enabled=is_enabled,
            free_tier_verified_at=spec.free_tier_verified_at,
            free_tier_notes=spec.free_tier_notes,
            credential_key=spec.credential_key,
            documentation_url=spec.documentation_url,
        )
        self._selected_model = selected_model
        self._client = OllamaClient(
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            default_temperature=default_temperature,
            default_max_tokens=default_max_tokens,
            transport=transport,
        )

    @property
    def metadata(self) -> AIProviderMetadata:
        return self._metadata

    def _resolve_model(self, request: AIGenerationRequest) -> str:
        chosen = (request.model or self._selected_model or "").strip()
        if not chosen:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                "No Ollama model is selected. Install and select a local model first.",
                provider_id=self.provider_id,
            )
        return chosen

    async def test_connection(self) -> AIConnectionTestResult:
        self.ensure_free_tier_eligible()
        return await self._client.test_connection()

    async def list_models(self) -> list[AIModelInfo]:
        self.ensure_free_tier_eligible()
        models, _ = await self._client.list_models()
        return models

    async def get_model_details(self, model_id: str) -> AIModelInfo:
        self.ensure_free_tier_eligible()
        return await self._client.get_model_details(model_id)

    async def generate(self, request: AIGenerationRequest) -> AIGenerationResult:
        self.ensure_free_tier_eligible()
        model_id = self._resolve_model(request)
        return await self._client.generate(request, model_id=model_id)

    async def generate_stream(self, request: AIGenerationRequest) -> AsyncIterator[AIStreamChunk]:
        self.ensure_free_tier_eligible()
        model_id = self._resolve_model(request)
        async for chunk in self._client.generate_stream(request, model_id=model_id):
            yield chunk

    async def pull_model(
        self,
        model_id: str,
        *,
        confirm_download: bool = False,
    ) -> AIModelPullResult:
        self.ensure_free_tier_eligible()
        return await self._client.pull_model(model_id, confirm_download=confirm_download)

    async def pull_model_stream(
        self,
        model_id: str,
        *,
        confirm_download: bool = False,
        cancel_event: object | None = None,
    ) -> AsyncIterator[AIModelPullProgress]:
        self.ensure_free_tier_eligible()
        async for progress in self._client.pull_model_stream(
            model_id,
            confirm_download=confirm_download,
            cancel_event=cancel_event,  # type: ignore[arg-type]
        ):
            yield progress

    async def delete_model(
        self,
        model_id: str,
        *,
        confirm_delete: bool = False,
    ) -> AIModelDeleteResult:
        self.ensure_free_tier_eligible()
        return await self._client.delete_model(model_id, confirm_delete=confirm_delete)
