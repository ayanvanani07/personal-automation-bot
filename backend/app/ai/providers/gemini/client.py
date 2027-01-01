"""Async HTTP client for Google Gemini Developer API free-tier inference."""

import asyncio
import json
import random
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import httpx2

from app.ai.configuration import (
    GEMINI_API_DOCS_URL,
    GEMINI_DEFAULT_BASE_URL,
    GEMINI_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    GEMINI_DEFAULT_INFERENCE_TIMEOUT_SECONDS,
    GEMINI_MAX_RESPONSE_BYTES,
    GEMINI_MAX_STREAM_CHARS,
    GEMINI_PROVIDER_ID,
    GEMINI_VERIFIED_FREE_MODELS,
    classify_gemini_model_tier,
    validate_gemini_base_url,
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
from app.ai.providers.openai_compat import (
    _extract_safe_rate_limit_headers,
    _parse_reset_delta_seconds,
    _parse_retry_after_header,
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
        timeout_seconds: float = GEMINI_DEFAULT_INFERENCE_TIMEOUT_SECONDS,
        connect_timeout_seconds: float = GEMINI_DEFAULT_CONNECT_TIMEOUT_SECONDS,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else ""
        self.base_url = validate_gemini_base_url(base_url, field_name="gemini_base_url")
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        self.connect_timeout_seconds = max(1.0, float(connect_timeout_seconds))
        self.default_temperature = default_temperature
        self.default_max_tokens = default_max_tokens
        self._transport = transport
        self.last_rate_limit_details: dict[str, Any] | None = None
        self._max_rate_limit_retries = 2
        self._max_transient_retries = 1
        self._max_retry_wait_seconds = 6.0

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
        effective_timeout = max(1.0, float(timeout_seconds or self.timeout_seconds))
        effective_connect = min(max(1.0, float(self.connect_timeout_seconds)), effective_timeout)
        timeout = httpx2.Timeout(
            connect=effective_connect,
            read=effective_timeout,
            write=min(15.0, effective_timeout),
            pool=effective_connect,
        )
        return httpx2.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            },
            transport=self._transport,
            trust_env=False,
        )

    def _parse_bounded_json(self, raw_bytes: bytes, *, context: str, model_id: str | None = None) -> Any:
        if len(raw_bytes) > GEMINI_MAX_RESPONSE_BYTES:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"Google Gemini {context} response exceeded the {GEMINI_MAX_RESPONSE_BYTES} byte limit.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=self._secrets(),
            )
        try:
            return json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"Google Gemini returned malformed JSON from {context}.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=self._secrets(),
            ) from exc

    def _assert_free_tier_model(self, model_id: str) -> str:
        normalized = model_id.removeprefix("models/").strip()
        tier = classify_gemini_model_tier(normalized)
        if tier == "deprecated_or_unavailable":
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                f"Gemini model '{normalized}' is deprecated or unsupported for generateContent. "
                "Refresh models in Settings to select a current Free Tier model.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized,
                secrets_to_scrub=self._secrets(),
            )
        if tier != "free_tier_eligible":
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Gemini model '{normalized}' is not on the verified Free Tier allowlist and is blocked "
                "under the zero-cost policy. Select a verified Flash/Flash-Lite/Hydrogen model, or switch to Ollama.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized,
                secrets_to_scrub=self._secrets(),
            )
        return normalized

    def _extract_error_detail(self, body_text: str) -> tuple[str, str, str]:
        try:
            parsed = json.loads(body_text)
            if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
                err_obj = parsed["error"]
                reason = ""
                details = err_obj.get("details")
                if isinstance(details, list):
                    for item in details:
                        if isinstance(item, dict) and item.get("reason"):
                            reason = str(item["reason"])
                            break
                return str(err_obj.get("status", "")), str(err_obj.get("message", "")), reason
        except json.JSONDecodeError:
            pass
        return "", body_text.strip(), ""

    def _map_http_error(
        self,
        status_code: int,
        body_text: str,
        *,
        model_id: str | None = None,
        headers: httpx2.Headers | None = None,
    ) -> AIProviderError:
        upstream_status, upstream_msg, upstream_reason = self._extract_error_detail(body_text)
        lowered = f"{upstream_status} {upstream_reason} {upstream_msg}".lower()
        secrets = self._secrets()
        headers_info = _extract_safe_rate_limit_headers(headers) if headers is not None else {}
        if headers_info:
            self.last_rate_limit_details = headers_info

        if "billing" in lowered or "paid tier" in lowered or "enable billing" in lowered:
            return AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                "Google Gemini rejected this request because billing or a paid tier is required. "
                "Paid usage is blocked by the zero-cost policy.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        auth_markers = (
            "api_key_invalid",
            "api_key_expired",
            "api key not valid",
            "api key expired",
            "invalid api key",
            "permission denied",
            "unauthenticated",
            "revoked",
        )
        if status_code in {401, 403} or (status_code == 400 and any(m in lowered for m in auth_markers)):
            return AIProviderError(
                AIErrorCode.AUTHENTICATION_FAILED,
                "Google Gemini authentication failed (invalid, expired, or revoked API key). "
                "Verify or replace your Google AI Studio API key in Settings.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 408:
            return AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Google Gemini request timed out (HTTP 408){' for model ' + repr(model_id) if model_id else ''}.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 413:
            return AIProviderError(
                AIErrorCode.UNSUPPORTED_CAPABILITY,
                "Google Gemini rejected request because prompt or payload size exceeded limit (HTTP 413). "
                "Shorten prompt or conversation history.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                details={"error_subtype": "request_too_large"},
                secrets_to_scrub=secrets,
            )

        if status_code == 400 and any(
            m in lowered
            for m in (
                "not supported for generatecontent",
                "is deprecated",
                "no longer available",
                "not found for api version",
                "unknown model",
            )
        ):
            return AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                f"Gemini model '{model_id or 'requested'}' is unavailable or deprecated for generateContent. "
                "Refresh models in Settings and select a current Free Tier model.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 404:
            return AIProviderError(
                AIErrorCode.MODEL_NOT_FOUND,
                f"Gemini model '{model_id or 'requested'}' was not found upstream (or may have been deprecated).",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 429 or upstream_status.upper() == "RESOURCE_EXHAUSTED":
            retry_sec = _parse_retry_after_header(headers_info.get("retry_after"))
            if retry_sec is None:
                retry_sec = _parse_reset_delta_seconds(
                    headers_info.get("reset_tokens") or headers_info.get("reset_requests")
                )
            quota_markers = ("quota", "daily", "per day", "limit: 0", "free_tier", "exceeded your current quota")
            is_daily = any(marker in lowered for marker in quota_markers) or (
                retry_sec is not None and retry_sec >= 3600.0
            )
            details: dict[str, Any] = {
                "rate_limit_kind": "daily_quota" if is_daily else "rpm",
            }
            if retry_sec is not None:
                rounded_retry = round(retry_sec, 2)
                details["retry_after_seconds"] = rounded_retry
                details["cooldown_until"] = (
                    utc_now() + timedelta(seconds=rounded_retry)
                ).isoformat()
            if headers_info:
                details["rate_limit_details"] = headers_info

            if is_daily:
                return AIProviderError(
                    AIErrorCode.FREE_QUOTA_EXHAUSTED,
                    "Google Gemini free-tier quota is exhausted. Automatic fallback to paid tiers is disabled; "
                    "wait for quota reset or switch manually to local Ollama.",
                    provider_id=GEMINI_PROVIDER_ID,
                    model_id=model_id,
                    details=details,
                    secrets_to_scrub=secrets,
                )
            wait_note = f" Retry in ~{retry_sec:.1f}s." if retry_sec is not None else ""
            return AIProviderError(
                AIErrorCode.RATE_LIMIT_EXCEEDED,
                f"Google Gemini free-tier rate limit exceeded.{wait_note} Wait before retrying or switch manually to local Ollama.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                details=details,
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
        free_note = GEMINI_VERIFIED_FREE_MODELS.get(
            normalized_id.lower(),
            "Free-tier eligible Gemini model (subject to Google AI Studio RPM/TPM/RPD limits; not unlimited).",
        )
        return AIModelInfo(
            id=normalized_id,
            name=wire.displayName or normalized_id,
            provider_id=GEMINI_PROVIDER_ID,
            description=wire.description or free_note,
            context_window=wire.inputTokenLimit,
            is_free_tier_verified=True,
            supports_streaming=True,
            supports_structured_output=True,
            details={
                "resource_name": wire.name,
                "version": wire.version,
                "input_token_limit": wire.inputTokenLimit,
                "output_token_limit": wire.outputTokenLimit,
                "supported_methods": wire.supportedGenerationMethods,
                "supports_system_instruction": True,
                "tier_status": "free_tier_eligible",
                "tier_note": free_note,
                "docs_url": GEMINI_API_DOCS_URL,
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

        if not contents:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "Gemini request requires a non-empty prompt or conversation message.",
                provider_id=GEMINI_PROVIDER_ID,
                secrets_to_scrub=self._secrets(),
            )

        payload: dict[str, Any] = {"contents": contents}
        if system_chunks:
            payload["systemInstruction"] = {
                "parts": [{"text": "\n\n".join(system_chunks)}]
            }

        gen_config: dict[str, Any] = {}
        effective_temp = (
            request.temperature if request.temperature is not None else self.default_temperature
        )
        effective_max_tokens = (
            request.max_tokens if request.max_tokens is not None else self.default_max_tokens
        )
        if effective_temp is not None:
            gen_config["temperature"] = effective_temp
        if effective_max_tokens is not None:
            gen_config["maxOutputTokens"] = effective_max_tokens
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
        if not text and candidate.finishReason in {
            "SAFETY",
            "RECITATION",
            "BLOCKLIST",
            "PROHIBITED_CONTENT",
            "SPII",
        }:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                f"Gemini blocked generated output ({candidate.finishReason}).",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=self._secrets(),
            )
        if not text and candidate.finishReason == "MAX_TOKENS":
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"Gemini model '{model_id}' hit MAX_TOKENS before returning answer text. "
                "Increase Max Output Tokens or shorten the prompt.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=model_id,
                secrets_to_scrub=self._secrets(),
            )
        return text, candidate.finishReason

    def _retry_delay_for_response(
        self,
        resp: httpx2.Response,
        *,
        attempt: int,
        model_id: str | None = None,
    ) -> float | None:
        """Compute bounded jittered retry wait for short transient 429/408/5xx; never retry auth/quota."""
        headers_info = _extract_safe_rate_limit_headers(resp.headers)
        if headers_info:
            self.last_rate_limit_details = headers_info
        if resp.status_code == 429:
            if attempt >= self._max_rate_limit_retries:
                return None
            mapped = self._map_http_error(
                resp.status_code,
                resp.text,
                model_id=model_id,
                headers=resp.headers,
            )
            if mapped.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED:
                return None
            ra = mapped.details.get("retry_after_seconds") if isinstance(mapped.details, dict) else None
            if isinstance(ra, int | float) and float(ra) > self._max_retry_wait_seconds:
                return None
            base = float(ra) if isinstance(ra, int | float) else 0.2 * (2**attempt)
            return min(self._max_retry_wait_seconds, max(0.05, base + random.uniform(0.05, 0.25)))

        if resp.status_code in {408, 500, 502, 503, 504} and attempt < self._max_transient_retries:
            ra = _parse_retry_after_header(headers_info.get("retry_after"))
            if ra is not None and ra > self._max_retry_wait_seconds:
                return None
            base = ra if ra is not None else 0.2 * (2**attempt)
            return min(self._max_retry_wait_seconds, max(0.05, base + random.uniform(0.05, 0.25)))
        return None

    async def list_models(self) -> tuple[list[AIModelInfo], int]:
        """List Gemini models discovered via GET /v1beta/models restricted to Free Tier eligible models."""
        collected: list[GeminiModelWire] = []
        page_token: str | None = None

        try:
            async with self._build_client(timeout_seconds=min(20.0, self.timeout_seconds)) as client:
                for _page in range(5):
                    params: dict[str, Any] = {"pageSize": 100}
                    if page_token:
                        params["pageToken"] = page_token
                    for attempt in range(1 + max(self._max_rate_limit_retries, self._max_transient_retries)):
                        resp = await client.get("/models", params=params)
                        wait_s = self._retry_delay_for_response(resp, attempt=attempt)
                        if wait_s is not None:
                            await asyncio.sleep(wait_s)
                            continue
                        break
                    assert resp is not None
                    if resp.status_code >= 400:
                        raise self._map_http_error(resp.status_code, resp.text, headers=resp.headers)

                    parsed_json = self._parse_bounded_json(resp.content, context="/v1beta/models")
                    if not isinstance(parsed_json, dict) or (
                        "models" not in parsed_json and parsed_json != {}
                    ):
                        raise AIProviderError(
                            AIErrorCode.INVALID_RESPONSE,
                            "Google Gemini returned unexpected JSON schema from /v1beta/models.",
                            provider_id=GEMINI_PROVIDER_ID,
                            secrets_to_scrub=self._secrets(),
                        )
                    try:
                        raw = GeminiModelsListResponse.model_validate(parsed_json)
                    except Exception as exc:
                        raise AIProviderError(
                            AIErrorCode.INVALID_RESPONSE,
                            "Google Gemini returned malformed JSON from /v1beta/models.",
                            provider_id=GEMINI_PROVIDER_ID,
                            secrets_to_scrub=self._secrets(),
                        ) from exc

                    collected.extend(raw.models)
                    if not raw.nextPageToken:
                        break
                    page_token = raw.nextPageToken
        except asyncio.CancelledError:
            raise
        except AIProviderError:
            raise
        except httpx2.ConnectTimeout as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Connection to Google Gemini API timed out after {self.connect_timeout_seconds:g}s.",
                provider_id=GEMINI_PROVIDER_ID,
                secrets_to_scrub=self._secrets(),
            ) from exc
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

        eligible: list[AIModelInfo] = []
        seen_ids: set[str] = set()
        excluded_count = 0
        for item in collected:
            tier = classify_gemini_model_tier(
                item.name,
                supported_methods=item.supportedGenerationMethods,
                description=item.description,
            )
            if tier == "free_tier_eligible":
                info = self._to_model_info(item)
                if info.id not in seen_ids:
                    seen_ids.add(info.id)
                    eligible.append(info)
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
            details_ok: dict[str, Any] = {
                "eligible_models": [m.id for m in models],
                "excluded_non_free_models": excluded_count,
            }
            if self.last_rate_limit_details:
                details_ok["rate_limit_details"] = self.last_rate_limit_details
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
                details=details_ok,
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

            err_details: dict[str, Any] = {"error_code": exc.ai_error_code.value}
            if isinstance(exc.details, dict):
                for key in ("rate_limit_kind", "retry_after_seconds", "cooldown_until", "rate_limit_details"):
                    if key in exc.details:
                        err_details[key] = exc.details[key]

            return AIConnectionTestResult(
                provider_id=GEMINI_PROVIDER_ID,
                success=False,
                status=conn_status,
                message=exc.message,
                latency_ms=latency_ms,
                available_models_count=0,
                tested_at=tested_at,
                details=err_details,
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
                max_attempts = 1 + max(self._max_rate_limit_retries, self._max_transient_retries)
                resp: httpx2.Response | None = None
                for attempt in range(max_attempts):
                    resp = await client.post(
                        f"/models/{normalized_model}:generateContent",
                        json=payload,
                    )
                    wait_s = self._retry_delay_for_response(
                        resp,
                        attempt=attempt,
                        model_id=normalized_model,
                    )
                    if wait_s is not None:
                        await asyncio.sleep(wait_s)
                        continue
                    break
                assert resp is not None
        except asyncio.CancelledError:
            raise
        except httpx2.ConnectTimeout as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Connection to Google Gemini timed out for model '{normalized_model}'.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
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
            raise self._map_http_error(
                resp.status_code,
                resp.text,
                model_id=normalized_model,
                headers=resp.headers,
            )

        headers_info = _extract_safe_rate_limit_headers(resp.headers)
        if headers_info:
            self.last_rate_limit_details = headers_info

        parsed_json = self._parse_bounded_json(
            resp.content,
            context="generateContent",
            model_id=normalized_model,
        )
        try:
            parsed = GeminiGenerateResponse.model_validate(parsed_json)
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
        raw_meta = (
            {"rate_limit_details": self.last_rate_limit_details}
            if self.last_rate_limit_details
            else {}
        )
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
            raw_metadata=raw_meta,
        )

    async def generate_stream(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
    ) -> AsyncIterator[AIStreamChunk]:
        """Stream SSE chunks from Gemini streamGenerateContent?alt=sse with size and cancellation safety."""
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
                            headers=resp.headers,
                        )

                    emitted_any = False
                    streamed_chars = 0
                    pending_finish_reason: str | None = None
                    pending_usage: AIUsageStats | None = None
                    done_emitted = False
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
                        if finish_reason is not None:
                            pending_finish_reason = finish_reason
                        if parsed.usageMetadata:
                            pending_usage = AIUsageStats(
                                prompt_tokens=parsed.usageMetadata.promptTokenCount,
                                completion_tokens=parsed.usageMetadata.candidatesTokenCount,
                                total_tokens=parsed.usageMetadata.totalTokenCount,
                            )
                        if not text:
                            if pending_finish_reason is not None or pending_usage is not None:
                                emitted_any = True
                            continue

                        streamed_chars += len(text)
                        if streamed_chars > GEMINI_MAX_STREAM_CHARS:
                            raise AIProviderError(
                                AIErrorCode.INVALID_RESPONSE,
                                f"Google Gemini streaming output exceeded the {GEMINI_MAX_STREAM_CHARS} character limit.",
                                provider_id=GEMINI_PROVIDER_ID,
                                model_id=normalized_model,
                                secrets_to_scrub=self._secrets(),
                            )
                        emitted_any = True
                        yield AIStreamChunk(
                            provider_id=GEMINI_PROVIDER_ID,
                            model=normalized_model,
                            delta=text,
                            done=False,
                            finish_reason=None,
                            usage=None,
                        )
                    if not emitted_any:
                        raise AIProviderError(
                            AIErrorCode.INVALID_RESPONSE,
                            "Google Gemini stream ended without emitting any chunks.",
                            provider_id=GEMINI_PROVIDER_ID,
                            model_id=normalized_model,
                            secrets_to_scrub=self._secrets(),
                        )
                    if not done_emitted:
                        done_emitted = True
                        yield AIStreamChunk(
                            provider_id=GEMINI_PROVIDER_ID,
                            model=normalized_model,
                            delta="",
                            done=True,
                            finish_reason=pending_finish_reason or "STOP",
                            usage=pending_usage,
                        )
        except asyncio.CancelledError:
            raise
        except AIProviderError:
            raise
        except httpx2.ConnectTimeout as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Connection to Google Gemini stream timed out for model '{normalized_model}'.",
                provider_id=GEMINI_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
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
