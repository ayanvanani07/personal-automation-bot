"""Async HTTP client for Google Gemini Developer API free-tier inference."""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from app.ai.configuration import (
    GEMINI_DEFAULT_BASE_URL,
    GEMINI_PROVIDER_ID,
    is_gemini_model_free_tier_verified,
    validate_http_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import (
    AIConnectionTestResult,
    AIGenerationRequest,
    AIGenerationResult,
    AIModelInfo,
    AIStreamChunk,
    AIUsageStats,
)
from app.ai.providers.gemini.schemas import (
    GeminiGenerateResponse,
    GeminiModelsListResponse,
    GeminiModelWire,
)
from app.ai.response_normalizer import normalize_generation_result
from app.core.constants import AIErrorCode, ProviderConnectionStatus
from app.utils.datetime_utils import utc_now


class GeminiClient:
    """Async REST client authenticating strictly via x-goog-api-key header."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = GEMINI_DEFAULT_BASE_URL,
        timeout_seconds: float = 60.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else ""
        self.base_url = validate_http_base_url(base_url, field_name="gemini_base_url")
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _secrets(self) -> tuple[str, ...]:
        return (self._api_key,) if self._api_key else ()

    def _require_api_key(self) -> str:
        if not self._api_key:
            raise AIProviderError(
                AIErrorCode.PROVIDER_NOT_CONFIGURED,
                "Google Gemini API key is not configured. Save a free-tier AI Studio API key in Settings or use local Ollama.",
                provider_id=GEMINI_PROVIDER_ID,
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
        return httpx2.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            },
            transport=self._transport,
        )

    def _assert_free_tier_model(self, model_id: str) -> str:
        normalized = model_id.removeprefix("models/").strip()
        if not is_gemini_model_free_tier_verified(normalized):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Gemini model '{normalized}' is not on the verified Free Tier allowlist and is blocked "
                "under the zero-cost policy. Select a verified Flash or Flash-Lite model, or switch to Ollama.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized,
                secrets_to_scrub=self._secrets(),
            )
        return normalized

    def _extract_error_detail(self, body_text: str) -> tuple[str, str]:
        try:
            parsed = json.loads(body_text)
            if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
                err_obj = parsed["error"]
                return str(err_obj.get("status", "")), str(err_obj.get("message", ""))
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
        upstream_status, upstream_msg = self._extract_error_detail(body_text)
        lowered = f"{upstream_status} {upstream_msg}".lower()
        secrets = self._secrets()

        if status_code in {401, 403}:
            if "billing" in lowered or "paid" in lowered:
                return AIProviderError(
                    AIErrorCode.PAID_PROVIDER_BLOCKED,
                    "Google Gemini rejected this request because billing or a paid tier is required. "
                    "Paid usage is blocked by the zero-cost policy.",
                    provider_id=GEMINI_PROVIDER_ID,
                    model_id=model_id,
                    secrets_to_scrub=secrets,
                )
            return AIProviderError(
                AIErrorCode.AUTHENTICATION_FAILED,
                "Google Gemini authentication failed. Verify your AI Studio API key in Settings.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 404:
            return AIProviderError(
                AIErrorCode.MODEL_NOT_FOUND,
                f"Gemini model '{model_id or 'requested'}' was not found upstream.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 429 or upstream_status.upper() == "RESOURCE_EXHAUSTED":
            quota_markers = ("quota", "daily", "limit: 0", "free_tier", "exceeded your current quota")
            if any(marker in lowered for marker in quota_markers):
                return AIProviderError(
                    AIErrorCode.FREE_QUOTA_EXHAUSTED,
                    "Google Gemini free-tier quota is exhausted. Automatic fallback to paid tiers is disabled; "
                    "wait for quota reset or switch manually to local Ollama.",
                    provider_id=GEMINI_PROVIDER_ID,
                    model_id=model_id,
                    secrets_to_scrub=secrets,
                )
            return AIProviderError(
                AIErrorCode.RATE_LIMIT_EXCEEDED,
                "Google Gemini free-tier rate limit exceeded. Wait before retrying or switch manually to local Ollama.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        return AIProviderError(
            AIErrorCode.PROVIDER_UNAVAILABLE,
            f"Google Gemini returned HTTP {status_code}: {upstream_msg or 'Upstream request failed.'}",
            provider_id=GEMINI_PROVIDER_ID,
            model_id=model_id,
            secrets_to_scrub=secrets,
        )

    def _to_model_info(self, wire: GeminiModelWire) -> AIModelInfo:
        normalized_id = wire.name.removeprefix("models/").strip()
        return AIModelInfo(
            id=normalized_id,
            name=wire.displayName or normalized_id,
            provider_id=GEMINI_PROVIDER_ID,
            description=wire.description,
            context_window=wire.inputTokenLimit,
            is_free_tier_verified=True,
            supports_streaming=True,
            supports_structured_output=True,
            details={
                "resource_name": wire.name,
                "input_token_limit": wire.inputTokenLimit,
                "output_token_limit": wire.outputTokenLimit,
                "supported_methods": wire.supportedGenerationMethods,
            },
        )

    def _build_generate_payload(self, request: AIGenerationRequest) -> dict[str, Any]:
        system_chunks: list[str] = []
        if request.system_prompt and request.system_prompt.strip():
            system_chunks.append(request.system_prompt.strip())

        contents: list[dict[str, Any]] = []
        for turn in request.messages:
            if turn.role == "system":
                system_chunks.append(turn.content)
                continue
            gemini_role = "model" if turn.role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": turn.content}]})

        if request.prompt and request.prompt.strip():
            contents.append({"role": "user", "parts": [{"text": request.prompt.strip()}]})

        payload: dict[str, Any] = {"contents": contents}
        if system_chunks:
            payload["systemInstruction"] = {
                "parts": [{"text": "\n\n".join(system_chunks)}]
            }

        gen_config: dict[str, Any] = {}
        if request.temperature is not None:
            gen_config["temperature"] = request.temperature
        if request.max_tokens is not None:
            gen_config["maxOutputTokens"] = request.max_tokens
        if request.response_format == "json":
            gen_config["responseMimeType"] = "application/json"
            if request.json_schema:
                gen_config["responseSchema"] = request.json_schema
        if gen_config:
            payload["generationConfig"] = gen_config
        return payload

    def _extract_candidate_text(
        self,
        parsed: GeminiGenerateResponse,
        *,
        model_id: str,
    ) -> tuple[str, str | None]:
        if parsed.promptFeedback and parsed.promptFeedback.blockReason and not parsed.candidates:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                f"Gemini blocked the prompt ({parsed.promptFeedback.blockReason}).",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=self._secrets(),
            )
        if not parsed.candidates:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Gemini response contained no candidates.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=self._secrets(),
            )
        candidate = parsed.candidates[0]
        parts = candidate.content.parts if candidate.content else []
        text = "".join(part.text or "" for part in parts)
        return text, candidate.finishReason

    async def list_models(self) -> tuple[list[AIModelInfo], int]:
        """List only Gemini models verified eligible on the Free Tier."""
        try:
            async with self._build_client(timeout_seconds=min(20.0, self.timeout_seconds)) as client:
                resp = await client.get("/models")
        except AIProviderError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                "Timed out connecting to Google Gemini API.",
                provider_id=GEMINI_PROVIDER_ID,
                secrets_to_scrub=self._secrets(),
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                "Unable to connect to Google Gemini API. Check internet access.",
                provider_id=GEMINI_PROVIDER_ID,
                secrets_to_scrub=self._secrets(),
            ) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text)

        try:
            raw = GeminiModelsListResponse.model_validate(resp.json())
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Google Gemini returned malformed JSON from /v1beta/models.",
                provider_id=GEMINI_PROVIDER_ID,
                secrets_to_scrub=self._secrets(),
            ) from exc

        eligible: list[AIModelInfo] = []
        excluded_count = 0
        for item in raw.models:
            if is_gemini_model_free_tier_verified(item.name, item.supportedGenerationMethods):
                eligible.append(self._to_model_info(item))
            else:
                excluded_count += 1
        return eligible, excluded_count

    async def test_connection(self) -> AIConnectionTestResult:
        """Verify Gemini API key authentication and list free-tier eligible models."""
        started = time.perf_counter()
        tested_at = utc_now()
        try:
            models, excluded_count = await self.list_models()
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return AIConnectionTestResult(
                provider_id=GEMINI_PROVIDER_ID,
                success=True,
                status=ProviderConnectionStatus.CONNECTED,
                message=(
                    f"Connected to Google Gemini Free Tier ({len(models)} eligible model(s) available; "
                    f"{excluded_count} paid/unsupported model(s) hidden)."
                ),
                latency_ms=latency_ms,
                available_models_count=len(models),
                tested_at=tested_at,
                details={
                    "eligible_models": [m.id for m in models],
                    "excluded_non_free_models": excluded_count,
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
                provider_id=GEMINI_PROVIDER_ID,
                success=False,
                status=conn_status,
                message=exc.message,
                latency_ms=latency_ms,
                available_models_count=0,
                tested_at=tested_at,
                details={"error_code": exc.ai_error_code.value},
            )

    async def get_model_details(self, model_id: str) -> AIModelInfo:
        normalized = self._assert_free_tier_model(model_id)
        models, _ = await self.list_models()
        for model in models:
            if model.id == normalized:
                return model
        raise AIProviderError(
            AIErrorCode.MODEL_NOT_FOUND,
            f"Free-tier Gemini model '{normalized}' was not found in available models.",
            provider_id=GEMINI_PROVIDER_ID,
            model_id=normalized,
            secrets_to_scrub=self._secrets(),
        )

    async def generate(self, request: AIGenerationRequest, *, model_id: str) -> AIGenerationResult:
        """Execute unary generateContent call against verified free-tier Gemini model."""
        normalized_model = self._assert_free_tier_model(model_id)
        payload = self._build_generate_payload(request)
        started = time.perf_counter()

        try:
            async with self._build_client(timeout_seconds=request.timeout_seconds) as client:
                resp = await client.post(
                    f"/models/{normalized_model}:generateContent",
                    json=payload,
                )
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Google Gemini request timed out for model '{normalized_model}'.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                "Failed to connect to Google Gemini API.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc

        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text, model_id=normalized_model)

        try:
            parsed = GeminiGenerateResponse.model_validate(resp.json())
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Google Gemini returned malformed JSON from generateContent.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc

        text, finish_reason = self._extract_candidate_text(parsed, model_id=normalized_model)
        usage = parsed.usageMetadata
        latency_ms = (time.perf_counter() - started) * 1000
        return normalize_generation_result(
            provider_id=GEMINI_PROVIDER_ID,
            model=normalized_model,
            raw_content=text,
            response_format=request.response_format,
            finish_reason=finish_reason,
            prompt_tokens=usage.promptTokenCount if usage else None,
            completion_tokens=usage.candidatesTokenCount if usage else None,
            total_tokens=usage.totalTokenCount if usage else None,
            latency_ms=latency_ms,
        )

    async def generate_stream(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
    ) -> AsyncIterator[AIStreamChunk]:
        """Stream SSE chunks from Gemini streamGenerateContent?alt=sse."""
        normalized_model = self._assert_free_tier_model(model_id)
        payload = self._build_generate_payload(request)

        try:
            async with (
                self._build_client(timeout_seconds=request.timeout_seconds) as client,
                client.stream(
                    "POST",
                    f"/models/{normalized_model}:streamGenerateContent",
                    params={"alt": "sse"},
                    json=payload,
                ) as resp,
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
                        if not data_str or data_str == "[DONE]":
                            continue
                        try:
                            parsed = GeminiGenerateResponse.model_validate(json.loads(data_str))
                        except Exception as exc:
                            raise AIProviderError(
                                AIErrorCode.INVALID_RESPONSE,
                                "Google Gemini emitted malformed SSE payload while streaming.",
                                provider_id=GEMINI_PROVIDER_ID,
                                model_id=normalized_model,
                                secrets_to_scrub=self._secrets(),
                            ) from exc

                        text, finish_reason = self._extract_candidate_text(
                            parsed,
                            model_id=normalized_model,
                        )
                        emitted_any = True
                        usage = None
                        is_done = finish_reason is not None
                        if parsed.usageMetadata and is_done:
                            usage = AIUsageStats(
                                prompt_tokens=parsed.usageMetadata.promptTokenCount,
                                completion_tokens=parsed.usageMetadata.candidatesTokenCount,
                                total_tokens=parsed.usageMetadata.totalTokenCount,
                            )
                        yield AIStreamChunk(
                            provider_id=GEMINI_PROVIDER_ID,
                            model=normalized_model,
                            delta=text,
                            done=is_done,
                            finish_reason=finish_reason,
                            usage=usage,
                        )
                    if not emitted_any:
                        raise AIProviderError(
                            AIErrorCode.INVALID_RESPONSE,
                            "Google Gemini stream ended without emitting any chunks.",
                            provider_id=GEMINI_PROVIDER_ID,
                            model_id=normalized_model,
                            secrets_to_scrub=self._secrets(),
                        )
        except AIProviderError:
            raise
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Google Gemini stream timed out for model '{normalized_model}'.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                "Lost connection to Google Gemini API during streaming.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
