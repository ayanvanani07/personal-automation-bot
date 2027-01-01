"""OpenRouter multi-model client enforcing strict pricing verification and free-only defaults."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import httpx2

from app.ai.configuration import (
    OPENROUTER_CATALOG_CACHE_TTL_SECONDS,
    OPENROUTER_DEFAULT_BASE_URL,
    OPENROUTER_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    OPENROUTER_DEFAULT_FREE_MODEL,
    OPENROUTER_DEFAULT_INFERENCE_TIMEOUT_SECONDS,
    OPENROUTER_PRICING_STATUS_FREE,
    OPENROUTER_PRICING_STATUS_UNVERIFIED,
    OPENROUTER_PROVIDER_ID,
    is_openrouter_model_free_tier_verified,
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
from app.ai.providers.openai_compat import (
    OPENAI_COMPAT_MAX_STREAM_CHARS,
    OpenAICompatAdapterProfile,
    OpenAICompatChatResponse,
    OpenAICompatClient,
    OpenAICompatModelsListResponse,
    _extract_safe_rate_limit_headers,
)
from app.ai.providers.openrouter.schemas import (
    build_openrouter_model_info,
    cached_dict_to_model_info,
    catalog_entry_to_cached_dict,
)
from app.ai.response_normalizer import normalize_generation_result
from app.core.constants import AIErrorCode, ProviderConnectionStatus
from app.utils.datetime_utils import utc_now

OPENROUTER_ATTRIBUTION_HEADERS: dict[str, str] = {
    "HTTP-Referer": "https://github.com/ayanvanani07/personal-automation-bot",
    "X-OpenRouter-Title": "Personal Automation Bot",
    "X-Title": "Personal Automation Bot",
}

_OPENROUTER_TIER_NOTE = (
    "OpenRouter multi-model gateway. Free-models-only mode positively verifies $0 prompt, completion, "
    "and request pricing via /api/v1/models and applies zero-balance free-tier rate limits."
)


def _validate_openrouter_free_model(
    model_id: str,
    pricing: dict[str, Any] | None,
) -> tuple[bool, str | None]:
    if not is_openrouter_model_free_tier_verified(model_id, pricing):
        return (
            False,
            (
                f"OpenRouter model '{model_id}' is not positively verified as $0 free by pricing metadata "
                "and is blocked under Free Models Only mode."
            ),
        )
    return True, None


OPENROUTER_PROFILE = OpenAICompatAdapterProfile(
    provider_id=OPENROUTER_PROVIDER_ID,
    display_label="OpenRouter",
    default_base_url=OPENROUTER_DEFAULT_BASE_URL,
    default_model=OPENROUTER_DEFAULT_FREE_MODEL,
    key_setup_hint="Save an OpenRouter API key (sk-or-v1-...) in Settings or use local Ollama.",
    model_validator=_validate_openrouter_free_model,
    extra_headers=OPENROUTER_ATTRIBUTION_HEADERS,
    paid_block_on_rejected_model=True,
    require_https_or_loopback=True,
    max_rate_limit_retries=2,
    max_transient_retries=1,
    retry_backoff_base_seconds=0.15,
    max_retry_wait_seconds=6.0,
    default_tier_note=_OPENROUTER_TIER_NOTE,
)


def _detect_rejected_optional_param(body_text: str) -> str | None:
    lowered = body_text.lower()
    unsupported_markers = (
        "unsupported",
        "not support",
        "does not support",
        "unknown parameter",
        "is not enabled",
        "extra_forbidden",
    )
    if not any(m in lowered for m in unsupported_markers):
        return None
    for candidate in ("response_format", "structured_outputs", "temperature", "max_tokens"):
        if candidate in lowered:
            return "response_format" if candidate == "structured_outputs" else candidate
    return None


class OpenRouterClient(OpenAICompatClient):
    """Async REST client for OpenRouter with dynamic catalog discovery, pricing gates, and parameter adaptation."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = OPENROUTER_DEFAULT_BASE_URL,
        timeout_seconds: float = OPENROUTER_DEFAULT_INFERENCE_TIMEOUT_SECONDS,
        connect_timeout_seconds: float = OPENROUTER_DEFAULT_CONNECT_TIMEOUT_SECONDS,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        free_models_only: bool = True,
        cached_models: dict[str, dict[str, Any]] | None = None,
        catalog_fetched_at: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            profile=OPENROUTER_PROFILE,
            api_key=api_key,
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            default_temperature=default_temperature,
            default_max_tokens=default_max_tokens,
            transport=transport,
        )
        self.free_models_only = free_models_only
        self._catalog_by_id: dict[str, AIModelInfo] = {}
        self._catalog_loaded: bool = False
        self._catalog_fetched_monotonic: float | None = None
        self.last_discovery_stats: dict[str, int] = {}

        if isinstance(cached_models, dict) and cached_models:
            for model_id, raw_item in cached_models.items():
                if not isinstance(raw_item, dict):
                    continue
                item_copy = dict(raw_item)
                item_copy.setdefault("id", model_id)
                rehydrated = cached_dict_to_model_info(
                    item_copy,
                    free_models_only=self.free_models_only,
                )
                if rehydrated is not None:
                    self._catalog_by_id[rehydrated.id] = rehydrated
            if self._catalog_by_id and catalog_fetched_at:
                try:
                    fetched_dt = datetime.fromisoformat(catalog_fetched_at)
                    age = max(0.0, (utc_now() - fetched_dt).total_seconds())
                    if age <= OPENROUTER_CATALOG_CACHE_TTL_SECONDS:
                        self._catalog_loaded = True
                        self._catalog_fetched_monotonic = time.monotonic() - age
                except ValueError:
                    pass

    def _is_catalog_fresh(self) -> bool:
        if not self._catalog_loaded or self._catalog_fetched_monotonic is None:
            return False
        return (time.monotonic() - self._catalog_fetched_monotonic) <= OPENROUTER_CATALOG_CACHE_TTL_SECONDS

    def export_catalog_cache(self) -> dict[str, dict[str, Any]]:
        """Serialize currently loaded OpenRouter catalog metadata for DB caching."""
        return {
            model_id: catalog_entry_to_cached_dict(info)
            for model_id, info in self._catalog_by_id.items()
        }

    async def list_catalog(
        self,
    ) -> tuple[list[AIModelInfo], list[AIModelInfo], dict[str, int]]:
        """Fetch /models and classify every model by pricing, availability, and selectability."""
        resp = await self._get_or_post_with_retry(
            "GET",
            "/models",
            timeout_seconds=min(20.0, self.timeout_seconds),
        )
        if resp.status_code >= 400:
            raise self._map_http_error(resp.status_code, resp.text, headers=resp.headers)

        parsed_json = self._parse_bounded_json(resp.content, context="/models")
        try:
            raw = OpenAICompatModelsListResponse.model_validate(parsed_json)
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "OpenRouter returned malformed JSON from /models.",
                provider_id=OPENROUTER_PROVIDER_ID,
                secrets_to_scrub=self._secrets(),
            ) from exc

        all_models: list[AIModelInfo] = []
        selectable: list[AIModelInfo] = []
        counts = {
            "total_count": 0,
            "free_count": 0,
            "paid_count": 0,
            "unverified_count": 0,
            "unavailable_count": 0,
        }

        catalog_map: dict[str, AIModelInfo] = {}
        for item in raw.data:
            info = build_openrouter_model_info(item, free_models_only=self.free_models_only)
            all_models.append(info)
            catalog_map[info.id] = info
            counts["total_count"] += 1

            p_status = info.details.get("pricing_status")
            is_avail = bool(info.details.get("is_available", True))
            if not is_avail:
                counts["unavailable_count"] += 1
            elif p_status == OPENROUTER_PRICING_STATUS_FREE:
                counts["free_count"] += 1
            elif p_status == OPENROUTER_PRICING_STATUS_UNVERIFIED:
                counts["unverified_count"] += 1
            else:
                counts["paid_count"] += 1

            if info.details.get("is_selectable"):
                selectable.append(info)

        def _sort_key(m: AIModelInfo) -> tuple[int, int, str]:
            default_rank = 0 if m.id == OPENROUTER_DEFAULT_FREE_MODEL else 1
            free_rank = 0 if m.is_free_tier_verified else 1
            return (default_rank, free_rank, m.id.lower())

        all_models.sort(key=_sort_key)
        selectable.sort(key=_sort_key)

        self._catalog_by_id = catalog_map
        self._catalog_loaded = True
        self._catalog_fetched_monotonic = time.monotonic()
        self.last_discovery_stats = counts
        return selectable, all_models, counts

    async def list_models(self) -> tuple[list[AIModelInfo], int]:
        """Return strictly permitted selectable models alongside hidden/blocked count."""
        selectable, all_models, _ = await self.list_catalog()
        excluded = max(0, len(all_models) - len(selectable))
        return selectable, excluded

    async def test_connection(self) -> AIConnectionTestResult:
        """Probe OpenRouter live auth + catalog, surfacing free/paid counts cleanly."""
        started = time.perf_counter()
        tested_at = utc_now()
        try:
            selectable, all_models, stats = await self.list_catalog()
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            excluded = max(0, len(all_models) - len(selectable))
            mode_desc = "Free Models Only" if self.free_models_only else "Paid Models Confirmed"
            note = f"{len(selectable)} selectable model(s) under {mode_desc}"
            if excluded > 0:
                note += f"; {excluded} paid/unverified/unavailable model(s) restricted"
            details: dict[str, Any] = {
                "eligible_models": [m.id for m in selectable],
                "excluded_non_free_models": excluded,
                "discovery_stats": stats,
                "free_models_only": self.free_models_only,
                "catalog_by_id": self.export_catalog_cache(),
            }
            if self.last_rate_limit_details:
                details["rate_limit_details"] = self.last_rate_limit_details
            return AIConnectionTestResult(
                provider_id=OPENROUTER_PROVIDER_ID,
                success=True,
                status=ProviderConnectionStatus.CONNECTED,
                message=f"Connected to OpenRouter ({note}).",
                latency_ms=latency_ms,
                available_models_count=len(selectable),
                tested_at=tested_at,
                details=details,
            )
        except AIProviderError:
            # Delegate consistent failure mapping to OpenAICompatClient.test_connection without re-fetching
            return await self._map_connection_error(started=started, tested_at=tested_at)

    async def _map_connection_error(
        self,
        *,
        started: float,
        tested_at: datetime,
    ) -> AIConnectionTestResult:
        try:
            await self.list_catalog()
        except AIProviderError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            if exc.ai_error_code == AIErrorCode.PROVIDER_NOT_CONFIGURED:
                conn_status = ProviderConnectionStatus.UNCONFIGURED
            elif exc.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED:
                conn_status = ProviderConnectionStatus.QUOTA_EXHAUSTED
            elif exc.ai_error_code == AIErrorCode.PAID_PROVIDER_BLOCKED:
                conn_status = ProviderConnectionStatus.BLOCKED
            elif exc.ai_error_code in {AIErrorCode.CONNECTION_FAILED, AIErrorCode.PROVIDER_UNAVAILABLE}:
                conn_status = ProviderConnectionStatus.DISCONNECTED
            else:
                conn_status = ProviderConnectionStatus.ERROR

            err_details: dict[str, Any] = {"error_code": exc.ai_error_code.value}
            if isinstance(exc.details, dict):
                for key in ("rate_limit_kind", "retry_after_seconds", "cooldown_until", "rate_limit_details"):
                    if key in exc.details:
                        err_details[key] = exc.details[key]

            return AIConnectionTestResult(
                provider_id=OPENROUTER_PROVIDER_ID,
                success=False,
                status=conn_status,
                message=exc.message,
                latency_ms=latency_ms,
                available_models_count=0,
                tested_at=tested_at,
                details=err_details,
            )
        raise AssertionError("unreachable")

    def _find_catalog_entry(self, model_id: str) -> AIModelInfo | None:
        if model_id in self._catalog_by_id:
            return self._catalog_by_id[model_id]
        lowered = model_id.lower()
        for existing_id, info in self._catalog_by_id.items():
            if existing_id.lower() == lowered:
                return info
        return None

    async def get_model_details(self, model_id: str) -> AIModelInfo:
        cleaned = model_id.strip()
        if not cleaned:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                "OpenRouter model identifier cannot be empty.",
                provider_id=OPENROUTER_PROVIDER_ID,
            )
        await self.list_catalog()
        found = self._find_catalog_entry(cleaned)
        if found is None:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_FOUND,
                f"OpenRouter model '{cleaned}' was not found in the live catalog.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=cleaned,
                secrets_to_scrub=self._secrets(),
            )
        return found

    async def _ensure_model_permitted_and_inspect(self, model_id: str) -> AIModelInfo | None:
        cleaned = model_id.strip()
        if not cleaned:
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                "No OpenRouter model is selected.",
                provider_id=OPENROUTER_PROVIDER_ID,
            )

        entry = self._find_catalog_entry(cleaned)
        is_default_free_router = cleaned.lower() == OPENROUTER_DEFAULT_FREE_MODEL

        # Refresh /models whenever pricing metadata is missing or stale (except uncached default openrouter/free router).
        needs_refresh = (entry is None and not is_default_free_router) or (
            entry is not None and not self._is_catalog_fresh()
        )
        if needs_refresh:
            await self.list_catalog()
            entry = self._find_catalog_entry(cleaned)

        if entry is None:
            if is_default_free_router and not self._catalog_loaded:
                return None
            if self.free_models_only:
                raise AIProviderError(
                    AIErrorCode.PAID_PROVIDER_BLOCKED,
                    (
                        f"OpenRouter model '{cleaned}' could not be positively verified as a $0 free model "
                        "in the current /models catalog and is blocked under Free Models Only mode."
                    ),
                    provider_id=OPENROUTER_PROVIDER_ID,
                    model_id=cleaned,
                    secrets_to_scrub=self._secrets(),
                )
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_FOUND,
                f"OpenRouter model '{cleaned}' was not found in the live /models catalog.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=cleaned,
                secrets_to_scrub=self._secrets(),
            )

        if not bool(entry.details.get("is_available", True)):
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_FOUND,
                f"OpenRouter model '{cleaned}' is currently marked unavailable upstream.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=cleaned,
                secrets_to_scrub=self._secrets(),
            )

        pricing_status = str(
            entry.details.get("pricing_status") or OPENROUTER_PRICING_STATUS_UNVERIFIED
        )
        if pricing_status == OPENROUTER_PRICING_STATUS_UNVERIFIED:
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                (
                    f"OpenRouter model '{cleaned}' has missing or ambiguous pricing metadata and "
                    "cannot be used safely."
                ),
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=cleaned,
                details={"pricing_status": pricing_status},
                secrets_to_scrub=self._secrets(),
            )

        if self.free_models_only and pricing_status != OPENROUTER_PRICING_STATUS_FREE:
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                (
                    f"OpenRouter model '{cleaned}' is a paid model and is blocked while "
                    "Free Models Only mode is enabled."
                ),
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=cleaned,
                details={"pricing_status": pricing_status},
                secrets_to_scrub=self._secrets(),
            )
        return entry

    def _build_adapted_chat_payload(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
        model_info: AIModelInfo | None,
        stream: bool,
        stripped_params: set[str],
    ) -> tuple[dict[str, Any], list[str], dict[str, int]]:
        payload = self._build_chat_payload(request, model_id=model_id, stream=stream)
        omitted: list[str] = sorted(stripped_params)
        clamped: dict[str, int] = {}

        if model_info is not None:
            supported = model_info.details.get("supported_parameters")
            if isinstance(supported, list):
                supported_set = {str(p).strip().lower() for p in supported}
                if "temperature" in payload and "temperature" not in supported_set:
                    payload.pop("temperature", None)
                    if "temperature" not in omitted:
                        omitted.append("temperature")
                if "max_tokens" in payload and "max_tokens" not in supported_set:
                    payload.pop("max_tokens", None)
                    if "max_tokens" not in omitted:
                        omitted.append("max_tokens")
                if (
                    "response_format" in payload
                    and "response_format" not in supported_set
                    and "structured_outputs" not in supported_set
                ):
                    payload.pop("response_format", None)
                    if "response_format" not in omitted:
                        omitted.append("response_format")

            max_out = model_info.details.get("output_token_limit")
            if (
                isinstance(max_out, int)
                and max_out > 0
                and isinstance(payload.get("max_tokens"), int)
                and payload["max_tokens"] > max_out
            ):
                payload["max_tokens"] = max_out
                clamped["max_tokens"] = max_out

        for p_name in stripped_params:
            if p_name in payload:
                payload.pop(p_name, None)

        return payload, omitted, clamped

    async def generate(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
    ) -> AIGenerationResult:
        """Execute verified OpenRouter unary generation with strict pricing & parameter adaptation."""
        model_info = await self._ensure_model_permitted_and_inspect(model_id)
        normalized_model = model_info.id if model_info else model_id.strip()
        started = time.perf_counter()

        stripped_params: set[str] = set()
        for adapt_attempt in range(2):
            payload, omitted, clamped = self._build_adapted_chat_payload(
                request,
                model_id=normalized_model,
                model_info=model_info,
                stream=False,
                stripped_params=stripped_params,
            )
            resp = await self._get_or_post_with_retry(
                "POST",
                "/chat/completions",
                json_body=payload,
                timeout_seconds=request.timeout_seconds,
                model_id=normalized_model,
            )
            if resp.status_code == 400 and adapt_attempt == 0:
                rejected_param = _detect_rejected_optional_param(resp.text)
                if rejected_param and rejected_param in payload and rejected_param not in stripped_params:
                    stripped_params.add(rejected_param)
                    continue
            break

        if resp.status_code >= 400:
            raise self._map_http_error(
                resp.status_code,
                resp.text,
                model_id=normalized_model,
                headers=resp.headers,
            )

        parsed_json = self._parse_bounded_json(
            resp.content,
            context="/chat/completions",
            model_id=normalized_model,
        )
        try:
            parsed = OpenAICompatChatResponse.model_validate(parsed_json)
        except Exception as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "OpenRouter returned malformed JSON from /chat/completions.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc

        if not parsed.choices or parsed.choices[0].message is None:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "OpenRouter response contained no completion choices.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            )

        choice = parsed.choices[0]
        raw_content = choice.message.content or ""
        if not raw_content.strip() and choice.finish_reason == "length" and choice.message.reasoning:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"OpenRouter model '{normalized_model}' exhausted max_tokens on internal reasoning before "
                "producing final answer text. Increase Max Output Tokens or choose another model.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            )

        usage = parsed.usage
        latency_ms = (time.perf_counter() - started) * 1000
        raw_meta: dict[str, Any] = {}
        if self.last_rate_limit_details:
            raw_meta["rate_limit_details"] = self.last_rate_limit_details
        if omitted:
            raw_meta["omitted_parameters"] = omitted
        if clamped:
            raw_meta["clamped_parameters"] = clamped

        return normalize_generation_result(
            provider_id=OPENROUTER_PROVIDER_ID,
            model=parsed.model or normalized_model,
            raw_content=raw_content,
            response_format=request.response_format,
            finish_reason=choice.finish_reason,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            total_tokens=usage.total_tokens if usage else None,
            latency_ms=latency_ms,
            raw_metadata=raw_meta,
        )

    async def generate_stream(
        self,
        request: AIGenerationRequest,
        *,
        model_id: str,
    ) -> AsyncIterator[AIStreamChunk]:
        """Stream OpenRouter SSE chunks after pricing & streaming capability validation."""
        model_info = await self._ensure_model_permitted_and_inspect(model_id)
        normalized_model = model_info.id if model_info else model_id.strip()
        if model_info is not None and not model_info.supports_streaming:
            raise AIProviderError(
                AIErrorCode.UNSUPPORTED_CAPABILITY,
                f"OpenRouter model '{normalized_model}' does not support streaming responses.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            )

        payload, _, _ = self._build_adapted_chat_payload(
            request,
            model_id=normalized_model,
            model_info=model_info,
            stream=True,
            stripped_params=set(),
        )
        try:
            async with (
                self._build_client(timeout_seconds=request.timeout_seconds) as client,
                client.stream("POST", "/chat/completions", json=payload) as resp,
            ):
                headers_info = _extract_safe_rate_limit_headers(resp.headers)
                if headers_info:
                    self.last_rate_limit_details = headers_info
                if resp.status_code >= 400:
                    body_bytes = await resp.aread()
                    body_text = body_bytes.decode("utf-8", errors="replace")
                    if resp.status_code == 400:
                        rejected = _detect_rejected_optional_param(body_text)
                        if rejected and rejected in payload:
                            retry_payload, _, _ = self._build_adapted_chat_payload(
                                request,
                                model_id=normalized_model,
                                model_info=model_info,
                                stream=True,
                                stripped_params={rejected},
                            )
                            async with client.stream("POST", "/chat/completions", json=retry_payload) as retry_resp:
                                if retry_resp.status_code >= 400:
                                    retry_bytes = await retry_resp.aread()
                                    raise self._map_http_error(
                                        retry_resp.status_code,
                                        retry_bytes.decode("utf-8", errors="replace"),
                                        model_id=normalized_model,
                                        headers=retry_resp.headers,
                                    )
                                async for chunk in self._iterate_sse_stream(retry_resp, normalized_model=normalized_model):
                                    yield chunk
                                return
                    raise self._map_http_error(
                        resp.status_code,
                        body_text,
                        model_id=normalized_model,
                        headers=resp.headers,
                    )

                async for chunk in self._iterate_sse_stream(resp, normalized_model=normalized_model):
                    yield chunk
        except asyncio.CancelledError:
            raise
        except AIProviderError:
            raise
        except httpx2.ConnectTimeout as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Connection to OpenRouter stream timed out for model '{normalized_model}'.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
        except httpx2.TimeoutException as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"OpenRouter stream timed out for model '{normalized_model}'.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
        except httpx2.TransportError as exc:
            raise AIProviderError(
                AIErrorCode.CONNECTION_FAILED,
                "Lost connection to OpenRouter API during streaming.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc

    async def _iterate_sse_stream(
        self,
        resp: httpx2.Response,
        *,
        normalized_model: str,
    ) -> AsyncIterator[AIStreamChunk]:
        emitted_any = False
        streamed_chars = 0
        last_model = normalized_model
        pending_finish_reason: str | None = None
        pending_usage: AIUsageStats | None = None
        done_emitted = False
        async for raw_line in resp.aiter_lines():
            line = raw_line.strip()
            if not line or not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if not data_str:
                continue
            if data_str == "[DONE]":
                if emitted_any and not done_emitted:
                    done_emitted = True
                    yield AIStreamChunk(
                        provider_id=OPENROUTER_PROVIDER_ID,
                        model=last_model,
                        delta="",
                        done=True,
                        finish_reason=pending_finish_reason or "stop",
                        usage=pending_usage,
                    )
                if emitted_any:
                    break
                continue

            try:
                parsed = OpenAICompatChatResponse.model_validate(json.loads(data_str))
            except Exception as exc:
                raise AIProviderError(
                    AIErrorCode.INVALID_RESPONSE,
                    "OpenRouter emitted malformed SSE chunk while streaming.",
                    provider_id=OPENROUTER_PROVIDER_ID,
                    model_id=normalized_model,
                    secrets_to_scrub=self._secrets(),
                ) from exc

            if parsed.model:
                last_model = parsed.model

            delta_text = ""
            if parsed.choices:
                first_choice = parsed.choices[0]
                if first_choice.delta and first_choice.delta.content:
                    delta_text = first_choice.delta.content
                if first_choice.finish_reason is not None:
                    pending_finish_reason = first_choice.finish_reason

            if parsed.usage and (
                parsed.usage.total_tokens is not None
                or parsed.usage.completion_tokens is not None
                or parsed.usage.prompt_tokens is not None
            ):
                pending_usage = AIUsageStats(
                    prompt_tokens=parsed.usage.prompt_tokens,
                    completion_tokens=parsed.usage.completion_tokens,
                    total_tokens=parsed.usage.total_tokens,
                )

            if not delta_text:
                if pending_finish_reason is not None or pending_usage is not None:
                    emitted_any = True
                continue

            streamed_chars += len(delta_text)
            if streamed_chars > OPENAI_COMPAT_MAX_STREAM_CHARS:
                raise AIProviderError(
                    AIErrorCode.INVALID_RESPONSE,
                    f"OpenRouter streaming output exceeded the {OPENAI_COMPAT_MAX_STREAM_CHARS} character limit.",
                    provider_id=OPENROUTER_PROVIDER_ID,
                    model_id=normalized_model,
                    secrets_to_scrub=self._secrets(),
                )

            emitted_any = True
            yield AIStreamChunk(
                provider_id=OPENROUTER_PROVIDER_ID,
                model=last_model,
                delta=delta_text,
                done=False,
                finish_reason=None,
                usage=None,
            )

        if not emitted_any:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                "OpenRouter stream ended without emitting any chunks.",
                provider_id=OPENROUTER_PROVIDER_ID,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            )
        if not done_emitted:
            done_emitted = True
            yield AIStreamChunk(
                provider_id=OPENROUTER_PROVIDER_ID,
                model=last_model,
                delta="",
                done=True,
                finish_reason=pending_finish_reason or "stop",
                usage=pending_usage,
            )
