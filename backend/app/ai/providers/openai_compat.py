"""Shared OpenAI-compatible schemas, client transport, and provider adapter helpers."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict, Field

from app.ai.base import AIProvider
from app.ai.configuration import (
    PROVIDER_SPEC_BY_ID,
    validate_http_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import (
    AIConnectionTestResult,
    AIGenerationRequest,
    AIGenerationResult,
    AIModelInfo,
    AIProviderMetadata,
    AIStreamChunk,
    AIUsageStats,
)
from app.ai.response_normalizer import normalize_generation_result
from app.core.constants import AIErrorCode, ProviderConnectionStatus
from app.utils.datetime_utils import utc_now


class OpenAICompatModelWire(BaseModel):
    """Normalized OpenAI-compatible /models item (covering Groq and OpenRouter)."""

    model_config = ConfigDict(extra="ignore")

    id: str
    name: str | None = None
    description: str | None = None
    owned_by: str | None = None
    context_window: int | None = None
    context_length: int | None = None
    active: bool | None = None
    pricing: dict[str, Any] | None = None


class OpenAICompatModelsListResponse(BaseModel):
    """Wire response for GET /models."""

    model_config = ConfigDict(extra="ignore")

    data: list[OpenAICompatModelWire] = Field(default_factory=list)


class OpenAICompatMessageWire(BaseModel):
    """Assistant message object in unary chat completion responses."""

    model_config = ConfigDict(extra="ignore")

    role: str | None = None
    content: str | None = None


class OpenAICompatDeltaWire(BaseModel):
    """Assistant delta object inside streaming SSE chat completion choices."""

    model_config = ConfigDict(extra="ignore")

    role: str | None = None
    content: str | None = None


class OpenAICompatChoiceWire(BaseModel):
    """Single choice in chat completion or SSE stream chunk."""

    model_config = ConfigDict(extra="ignore")

    index: int = 0
    message: OpenAICompatMessageWire | None = None
    delta: OpenAICompatDeltaWire | None = None
    finish_reason: str | None = None


class OpenAICompatUsageWire(BaseModel):
    """Token accounting metadata reported by OpenAI-compatible providers."""

    model_config = ConfigDict(extra="ignore")

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class OpenAICompatChatResponse(BaseModel):
    """Wire response contract for POST /chat/completions."""

    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    model: str | None = None
    choices: list[OpenAICompatChoiceWire] = Field(default_factory=list)
    usage: OpenAICompatUsageWire | None = None


@dataclass(frozen=True)
class OpenAICompatAdapterProfile:
    """Provider-specific identity, default routing, headers, and eligibility checks."""

    provider_id: str
    display_label: str
    default_base_url: str
    default_model: str
    key_setup_hint: str
    model_validator: Callable[[str, dict[str, Any] | None], tuple[bool, str | None]]
    extra_headers: dict[str, str] | None = None
    paid_block_on_rejected_model: bool = True


class OpenAICompatClient:
    """Reusable async REST client for OpenAI-compatible providers without duplicated transport code."""

    def __init__(
        self,
        *,
        profile: OpenAICompatAdapterProfile,
        api_key: str | None,
        base_url: str | None = None,
        timeout_seconds: float = 60.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.profile = profile
        self._api_key = api_key.strip() if api_key else ""
        self.base_url = validate_http_base_url(
            base_url or profile.default_base_url,
            field_name=f"{profile.provider_id}_base_url",
        )
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _secrets(self) -> tuple[str, ...]:
        return (self._api_key,) if self._api_key else ()

    def _require_api_key(self) -> str:
        if not self._api_key:
            raise AIProviderError(
                AIErrorCode.PROVIDER_NOT_CONFIGURED,
                f"{self.profile.display_label} API key is not configured. {self.profile.key_setup_hint}",
                provider_id=self.profile.provider_id,
            )
        return self._api_key

    def _build_client(self, timeout_seconds: float | None = None) -> httpx2.AsyncClient:
        api_key = self._require_api_key()
        effective_timeout = timeout_seconds or self.timeout_seconds
        timeout = httpx2.Timeout(
            connect=min(10.0, effective_timeout),
            read=effective_timeout,
            write=min(15.0, effective_timeout),
            pool=min(10.0, effective_timeout),
        )
        headers: dict[str, str] = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if self.profile.extra_headers:
            headers.update(self.profile.extra_headers)
        return httpx2.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers=headers,
            transport=self._transport,
        )

    def _assert_allowed_model(self, model_id: str) -> str:
        cleaned = model_id.strip()
        allowed, reason = self.profile.model_validator(cleaned, None)
        if not allowed:
            err_code = (
                AIErrorCode.PAID_PROVIDER_BLOCKED
                if self.profile.paid_block_on_rejected_model
                else AIErrorCode.MODEL_NOT_AVAILABLE
            )
            raise AIProviderError(
                err_code,
                reason or f"Model '{cleaned}' is not permitted on {self.profile.display_label}.",
                provider_id=self.profile.provider_id,
                model_id=cleaned,
                secrets_to_scrub=self._secrets(),
            )
        return cleaned

    def _extract_error_message(self, body_text: str) -> tuple[str, str]:
        try:
            parsed = json.loads(body_text)
            if isinstance(parsed, dict):
                err = parsed.get("error")
                if isinstance(err, dict):
                    return str(err.get("code", err.get("type", ""))), str(
                        err.get("message", "")
                    )
                if isinstance(err, str):
                    return "", err
                if isinstance(parsed.get("message"), str):
                    return "", str(parsed["message"])
        except json.JSONDecodeError:
            pass
        return "", body_text.strip()

    def _map_http_error(
        self,
        status_code: int,
        body_text: str,
        *,
        model_id: str | None = None,
    ) -> AIProviderError:
        upstream_code, upstream_msg = self._extract_error_message(body_text)
        lowered = f"{upstream_code} {upstream_msg}".lower()
        secrets = self._secrets()
        pid = self.profile.provider_id
        label = self.profile.display_label

        if status_code == 402 or (
            status_code == 403
            and any(marker in lowered for marker in ("billing", "payment", "paid", "add credits", "insufficient credits"))
        ):
            return AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"{label} rejected this request because credits, payment, or a paid tier is required. "
                "Paid usage is blocked by the zero-cost policy.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code in {401, 403}:
            return AIProviderError(
                AIErrorCode.AUTHENTICATION_FAILED,
                f"{label} authentication failed. Verify your API key in Settings.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 404:
            return AIProviderError(
                AIErrorCode.MODEL_NOT_FOUND,
                f"{label} model '{model_id or 'requested'}' was not found upstream.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code in {413, 429} or "rate_limit" in lowered or "too many requests" in lowered:
            quota_markers = ("quota", "daily", "rpd", "tpd", "free_tier", "exhausted", "limit: 0", "credits")
            if any(marker in lowered for marker in quota_markers):
                return AIProviderError(
                    AIErrorCode.FREE_QUOTA_EXHAUSTED,
                    f"{label} free-tier quota is exhausted. Automatic paid fallback is disabled; "
                    "wait for reset or switch manually to local Ollama.",
                    provider_id=pid,
                    model_id=model_id,
                    secrets_to_scrub=secrets,
                )
            return AIProviderError(
                AIErrorCode.RATE_LIMIT_EXCEEDED,
                f"{label} rate limit exceeded. Wait briefly before retrying or switch manually to Ollama.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        return AIProviderError(
            AIErrorCode.PROVIDER_UNAVAILABLE,
            f"{label} returned HTTP {status_code}: {upstream_msg or 'Upstream request failed.'}",
            provider_id=pid,
            model_id=model_id,
            secrets_to_scrub=secrets,
        )

    def _to_model_info(self, wire: OpenAICompatModelWire) -> AIModelInfo:
        context_len = wire.context_window or wire.context_length
        details: dict[str, Any] = {}
        if wire.owned_by:
            details["owned_by"] = wire.owned_by
        if wire.pricing:
            details["pricing"] = wire.pricing
        return AIModelInfo(
            id=wire.id,
            name=wire.name or wire.id,
            provider_id=self.profile.provider_id,
            description=wire.description,
            context_window=context_len,
            is_free_tier_verified=True,
            supports_streaming=True,
            supports_structured_output=True,
            details=details,
        )

    def _build_chat_payload(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
        stream: bool,
    ) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        system_chunks: list[str] = []
        if request.system_prompt and request.system_prompt.strip():
            system_chunks.append(request.system_prompt.strip())

        has_json_word = any("json" in chunk.lower() for chunk in system_chunks)
        for turn in request.messages:
            if turn.role == "system":
                system_chunks.append(turn.content)
                if "json" in turn.content.lower():
                    has_json_word = True
                continue
            if "json" in turn.content.lower():
                has_json_word = True

        if request.prompt and "json" in request.prompt.lower():
            has_json_word = True

        # OpenAI-compatible JSON object mode rejects payloads if 'json' never appears in messages.
        if request.response_format == "json" and not has_json_word:
            system_chunks.append("Respond with valid JSON.")

        if system_chunks:
            messages.append({"role": "system", "content": "\n\n".join(system_chunks)})

        for turn in request.messages:
            if turn.role != "system":
                messages.append({"role": turn.role, "content": turn.content})

        if request.prompt and request.prompt.strip():
            messages.append({"role": "user", "content": request.prompt.strip()})

        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "stream": stream,
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def list_models(self) -> tuple[list[AIModelInfo], int]:
        """Retrieve and filter upstream models strictly to eligible free/chat models."""
        pid = self.profile.provider_id
        label = self.profile.display_label
        try:
            async with self._build_client(timeout_seconds=min(20.0, self.timeout_seconds)) as client:
                resp = await client.get("/models")
        except AIProviderError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Timed out connecting to {label} API.",
                provider_id=pid,
                secrets_to_scrub=self._secrets(),
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                f"Unable to connect to {label} API. Check internet access.",
                provider_id=pid,
                secrets_to_scrub=self._secrets(),
            ) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text)

        try:
            raw = OpenAICompatModelsListResponse.model_validate(resp.json())
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"{label} returned malformed JSON from /models.",
                provider_id=pid,
                secrets_to_scrub=self._secrets(),
            ) from exc

        eligible: list[AIModelInfo] = []
        excluded = 0
        for item in raw.data:
            if item.active is False:
                excluded += 1
                continue
            allowed, _ = self.profile.model_validator(item.id, item.pricing)
            if allowed:
                eligible.append(self._to_model_info(item))
            else:
                excluded += 1

        eligible.sort(
            key=lambda m: (0 if m.id == self.profile.default_model else 1, m.id.lower())
        )
        return eligible, excluded

    async def test_connection(self) -> AIConnectionTestResult:
        """Probe live credentials and upstream model availability cleanly."""
        started = time.perf_counter()
        tested_at = utc_now()
        try:
            models, excluded = await self.list_models()
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            note = f"{len(models)} eligible model(s) available"
            if excluded > 0:
                note += f"; {excluded} paid/unsupported model(s) hidden"
            return AIConnectionTestResult(
                provider_id=self.profile.provider_id,
                success=True,
                status=ProviderConnectionStatus.CONNECTED,
                message=f"Connected to {self.profile.display_label} ({note}).",
                latency_ms=latency_ms,
                available_models_count=len(models),
                tested_at=tested_at,
                details={
                    "eligible_models": [m.id for m in models],
                    "excluded_non_free_models": excluded,
                },
            )
        except AIProviderError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            if exc.ai_error_code == AIErrorCode.PROVIDER_NOT_CONFIGURED:
                conn_status = ProviderConnectionStatus.UNCONFIGURED
            elif exc.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED:
                conn_status = ProviderConnectionStatus.QUOTA_EXHAUSTED
            elif exc.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED:
                conn_status = ProviderConnectionStatus.BLOCKED
            elif exc.ai_error_code == AIErrorCode.CONNECTION_FAILED:
                conn_status = ProviderConnectionStatus.DISCONNECTED
            else:
                conn_status = ProviderConnectionStatus.ERROR

            return AIConnectionTestResult(
                provider_id=self.profile.provider_id,
                success=False,
                status=conn_status,
                message=exc.message,
                latency_ms=latency_ms,
                available_models_count=0,
                tested_at=tested_at,
                details={"error_code": exc.ai_error_code.value},
            )

    async def get_model_details(self, model_id: str) -> AIModelInfo:
        normalized = self._assert_allowed_model(model_id)
        models, _ = await self.list_models()
        for model in models:
            if model.id.lower() == normalized.lower():
                return model
        raise AIProviderError(
            AIErrorCode.MODEL_NOT_FOUND,
            f"{self.profile.display_label} model '{normalized}' was not found in available models.",
            provider_id=self.profile.provider_id,
            model_id=normalized,
            secrets_to_scrub=self._secrets(),
        )

    async def generate(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
    ) -> AIGenerationResult:
        """Execute unary POST /chat/completions and normalize into AIGenerationResult."""
        normalized_model = self._assert_allowed_model(model_id)
        payload = self._build_chat_payload(request, model_id=normalized_model, stream=False)
        started = time.perf_counter()
        pid = self.profile.provider_id
        label = self.profile.display_label

        try:
            async with self._build_client(timeout_seconds=request.timeout_seconds) as client:
                resp = await client.post("/chat/completions", json=payload)
        except AIProviderError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"{label} request timed out for model '{normalized_model}'.",
                provider_id=pid,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                f"Failed to connect to {label} API.",
                provider_id=pid,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text, model_id=normalized_model)

        try:
            parsed = OpenAICompatChatResponse.model_validate(resp.json())
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"{label} returned malformed JSON from /chat/completions.",
                provider_id=pid,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc

        if not parsed.choices or parsed.choices[0].message is None:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"{label} response contained no completion choices.",
                provider_id=pid,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            )

        choice = parsed.choices[0]
        raw_content = choice.message.content or ""
        usage = parsed.usage
        latency_ms = (time.perf_counter() - started) * 1000
        return normalize_generation_result(
            provider_id=pid,
            model=parsed.model or normalized_model,
            raw_content=raw_content,
            response_format=request.response_format,
            finish_reason=choice.finish_reason,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            total_tokens=usage.total_tokens if usage else None,
            latency_ms=latency_ms,
        )

    async def generate_stream(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
    ) -> AsyncIterator[AIStreamChunk]:
        """Stream OpenAI-compatible SSE chunks cleanly into normalized AIStreamChunk frames."""
        normalized_model = self._assert_allowed_model(model_id)
        payload = self._build_chat_payload(request, model_id=normalized_model, stream=True)
        pid = self.profile.provider_id
        label = self.profile.display_label

        try:
            async with (
                self._build_client(timeout_seconds=request.timeout_seconds) as client,
                client.stream("POST", "/chat/completions", json=payload) as resp,
            ):
                if resp.status_code >= 400:
                    body_bytes = await resp.aread()
                    raise self._map_http_error(
                        resp.status_code,
                        body_bytes.decode("utf-8", errors="replace"),
                        model_id=normalized_model,
                    )

                emitted_any = False
                async for raw_line in resp.aiter_lines():
                    line = raw_line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str:
                        continue
                    if data_str == "[DONE]":
                        if emitted_any:
                            break
                        continue

                    try:
                        parsed = OpenAICompatChatResponse.model_validate(json.loads(data_str))
                    except Exception as exc:
                        raise AIProviderError(
                            AIErrorCode.INVALID_RESPONSE,
                            f"{label} emitted malformed SSE chunk while streaming.",
                            provider_id=pid,
                            model_id=normalized_model,
                            secrets_to_scrub=self._secrets(),
                        ) from exc

                    delta_text = ""
                    finish_reason: str | None = None
                    if parsed.choices:
                        first_choice = parsed.choices[0]
                        if first_choice.delta and first_choice.delta.content:
                            delta_text = first_choice.delta.content
                        finish_reason = first_choice.finish_reason

                    usage = None
                    is_done = finish_reason is not None
                    if parsed.usage and (
                        parsed.usage.total_tokens is not None
                        or parsed.usage.completion_tokens is not None
                    ):
                        is_done = True
                        usage = AIUsageStats(
                            prompt_tokens=parsed.usage.prompt_tokens,
                            completion_tokens=parsed.usage.completion_tokens,
                            total_tokens=parsed.usage.total_tokens,
                        )

                    if not delta_text and not is_done:
                        continue

                    emitted_any = True
                    yield AIStreamChunk(
                        provider_id=pid,
                        model=parsed.model or normalized_model,
                        delta=delta_text,
                        done=is_done,
                        finish_reason=finish_reason,
                        usage=usage,
                    )

                if not emitted_any:
                    raise AIProviderError(
                        AIErrorCode.INVALID_RESPONSE,
                        f"{label} stream ended without emitting any chunks.",
                        provider_id=pid,
                        model_id=normalized_model,
                        secrets_to_scrub=self._secrets(),
                    )
        except AIProviderError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"{label} stream timed out for model '{normalized_model}'.",
                provider_id=pid,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                f"Lost connection to {label} API during streaming.",
                provider_id=pid,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc


class OpenAICompatProviderBase(AIProvider):
    """Base AIProvider wrapper delegating to OpenAICompatClient with zero-cost enforcement."""

    def __init__(
        self,
        *,
        provider_id: str,
        client: OpenAICompatClient,
        default_model: str,
        selected_model: str | None = None,
        is_enabled: bool = True,
        is_available: bool = False,
    ) -> None:
        spec = PROVIDER_SPEC_BY_ID[provider_id]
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
        self._default_model = default_model
        self._client = client

    @property
    def metadata(self) -> AIProviderMetadata:
        return self._metadata

    async def _resolve_model(self, request: AIGenerationRequest) -> str:
        explicit = (request.model or self._selected_model or "").strip()
        if explicit:
            return explicit
        try:
            models = await self.list_models()
        except AIProviderError as exc:
            if exc.ai_error_code == AIErrorCode.MODEL_NOT_FOUND and self._default_model:
                return self._default_model
            raise
        if models:
            model_ids = [m.id for m in models]
            if self._default_model and self._default_model in model_ids:
                return self._default_model
            return model_ids[0]
        if self._default_model:
            return self._default_model
        raise AIProviderError(
            AIErrorCode.MODEL_NOT_AVAILABLE,
            f"No eligible model is available for provider '{self.provider_id}'.",
            provider_id=self.provider_id,
        )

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
        model_id = await self._resolve_model(request)
        return await self._client.generate(request, model_id=model_id)

    async def generate_stream(self, request: AIGenerationRequest) -> AsyncIterator[AIStreamChunk]:
        self.ensure_free_tier_eligible()
        model_id = await self._resolve_model(request)
        async for chunk in self._client.generate_stream(request, model_id=model_id):
            yield chunk
