"""Shared OpenAI-compatible schemas, client transport, and provider adapter helpers."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import timedelta
from email.utils import parsedate_to_datetime
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict, Field

from app.ai.base import AIProvider
from app.ai.configuration import (
    OPENAI_COMPAT_MAX_RESPONSE_BYTES,
    OPENAI_COMPAT_MAX_STREAM_CHARS,
    PROVIDER_SPEC_BY_ID,
    validate_http_base_url,
    validate_https_or_loopback_base_url,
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
    canonical_slug: str | None = None
    owned_by: str | None = None
    context_window: int | None = None
    context_length: int | None = None
    max_completion_tokens: int | None = None
    active: bool | None = None
    pricing: dict[str, Any] | None = None
    architecture: dict[str, Any] | None = None
    supported_parameters: list[str] | None = None
    top_provider: dict[str, Any] | None = None
    per_request_limits: dict[str, Any] | None = None


class OpenAICompatModelsListResponse(BaseModel):
    """Wire response for GET /models."""

    model_config = ConfigDict(extra="ignore")

    data: list[OpenAICompatModelWire] = Field(default_factory=list)


class OpenAICompatMessageWire(BaseModel):
    """Assistant message object in unary chat completion responses."""

    model_config = ConfigDict(extra="ignore")

    role: str | None = None
    content: str | None = None
    reasoning: str | None = None


class OpenAICompatDeltaWire(BaseModel):
    """Assistant delta object inside streaming SSE chat completion choices."""

    model_config = ConfigDict(extra="ignore")

    role: str | None = None
    content: str | None = None
    reasoning: str | None = None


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
    """Provider-specific identity, default routing, headers, retry policy, and eligibility checks."""

    provider_id: str
    display_label: str
    default_base_url: str
    default_model: str
    key_setup_hint: str
    model_validator: Callable[[str, dict[str, Any] | None], tuple[bool, str | None]]
    extra_headers: dict[str, str] | None = None
    paid_block_on_rejected_model: bool = True
    require_https_or_loopback: bool = False
    max_rate_limit_retries: int = 0
    max_transient_retries: int = 0
    retry_backoff_base_seconds: float = 0.25
    max_retry_wait_seconds: float = 6.0
    default_tier_note: str | None = None


_DURATION_TOKEN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", re.IGNORECASE)
_TRY_AGAIN_RE = re.compile(
    r"try again in\s+([0-9hms.\s]+?)(?:\s*\(|[.,;]|$)", re.IGNORECASE
)


def _parse_duration_seconds(raw_value: str | None) -> float | None:
    """Parse duration expressions like '674ms', '4.12s', '14m24s', or '1h2m'."""
    if not raw_value:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    try:
        numeric = float(cleaned)
        return max(0.0, numeric)
    except ValueError:
        pass
    total_seconds = 0.0
    matched = False
    for num_text, unit in _DURATION_TOKEN_RE.findall(cleaned):
        matched = True
        amount = float(num_text)
        u = unit.lower()
        if u == "ms":
            total_seconds += amount / 1000.0
        elif u == "s":
            total_seconds += amount
        elif u == "m":
            total_seconds += amount * 60.0
        elif u == "h":
            total_seconds += amount * 3600.0
    return total_seconds if matched else None


def _parse_retry_after_header(raw_header: str | None) -> float | None:
    if not raw_header:
        return None
    duration = _parse_duration_seconds(raw_header)
    if duration is not None:
        return duration
    try:
        target_dt = parsedate_to_datetime(raw_header.strip())
        if target_dt.tzinfo is None:
            return None
        delta = (target_dt - utc_now()).total_seconds()
        return max(0.0, delta)
    except (TypeError, ValueError):
        return None


def _parse_reset_delta_seconds(raw_value: str | None) -> float | None:
    """Parse duration tokens (25s, 500ms) or Unix epoch seconds/ms reset timestamps cleanly."""
    if not raw_value:
        return None
    stripped = raw_value.strip()
    try:
        numeric = float(stripped)
        if numeric >= 1_000_000_000:
            epoch_sec = numeric / 1000.0 if numeric >= 1_000_000_000_000 else numeric
            return max(0.0, epoch_sec - time.time())
    except ValueError:
        pass
    return _parse_duration_seconds(stripped)


def _extract_safe_rate_limit_headers(headers: httpx2.Headers) -> dict[str, Any]:
    """Capture non-sensitive rate-limit headers from an upstream response cleanly."""
    safe: dict[str, Any] = {}
    mapping = {
        "retry-after": "retry_after",
        "x-ratelimit-limit-requests": "limit_requests",
        "x-ratelimit-remaining-requests": "remaining_requests",
        "x-ratelimit-reset-requests": "reset_requests",
        "x-ratelimit-limit-tokens": "limit_tokens",
        "x-ratelimit-remaining-tokens": "remaining_tokens",
        "x-ratelimit-reset-tokens": "reset_tokens",
    }
    for raw_key, dest_key in mapping.items():
        val = headers.get(raw_key)
        if val is not None and str(val).strip():
            safe[dest_key] = str(val).strip()

    fallback_mapping = {
        "x-ratelimit-limit": "limit_requests",
        "x-ratelimit-remaining": "remaining_requests",
        "x-ratelimit-reset": "reset_requests",
    }
    for raw_key, dest_key in fallback_mapping.items():
        if dest_key not in safe:
            val = headers.get(raw_key)
            if val is not None and str(val).strip():
                safe[dest_key] = str(val).strip()
    return safe


class OpenAICompatClient:
    """Reusable async REST client for OpenAI-compatible providers without duplicated transport code."""

    def __init__(
        self,
        *,
        profile: OpenAICompatAdapterProfile,
        api_key: str | None,
        base_url: str | None = None,
        timeout_seconds: float = 60.0,
        connect_timeout_seconds: float = 10.0,
        default_temperature: float | None = None,
        default_max_tokens: int | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.profile = profile
        self._api_key = api_key.strip() if api_key else ""
        raw_base = base_url or profile.default_base_url
        self.base_url = (
            validate_https_or_loopback_base_url(
                raw_base,
                field_name=f"{profile.provider_id}_base_url",
            )
            if profile.require_https_or_loopback
            else validate_http_base_url(
                raw_base,
                field_name=f"{profile.provider_id}_base_url",
            )
        )
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        self.connect_timeout_seconds = max(1.0, float(connect_timeout_seconds))
        self.default_temperature = default_temperature
        self.default_max_tokens = default_max_tokens
        self._transport = transport
        self.last_rate_limit_details: dict[str, Any] | None = None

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
        effective_timeout = max(1.0, float(timeout_seconds or self.timeout_seconds))
        effective_connect = min(self.connect_timeout_seconds, effective_timeout)
        timeout = httpx2.Timeout(
            connect=effective_connect,
            read=effective_timeout,
            write=min(15.0, effective_timeout),
            pool=effective_connect,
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
            trust_env=False,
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

    def _classify_rate_limit(
        self,
        status_code: int,
        lowered_msg: str,
        headers_info: dict[str, Any],
        *,
        model_id: str | None = None,
    ) -> tuple[str, AIErrorCode, float | None, str]:
        label = self.profile.display_label
        retry_sec = _parse_retry_after_header(headers_info.get("retry_after"))
        if retry_sec is None:
            m_try = _TRY_AGAIN_RE.search(lowered_msg)
            if m_try:
                retry_sec = _parse_duration_seconds(m_try.group(1))
        if retry_sec is None:
            retry_sec = _parse_reset_delta_seconds(
                headers_info.get("reset_tokens") or headers_info.get("reset_requests")
            )

        daily_markers = (
            "quota",
            "daily",
            "per day",
            "per-day",
            "tokens per day",
            "requests per day",
            "rpd",
            "tpd",
            "exhausted",
            "limit: 0",
        )
        if any(marker in lowered_msg for marker in daily_markers) or (
            retry_sec is not None and retry_sec >= 3600.0
        ):
            reset_hint = (
                f" Expected reset in ~{round(retry_sec / 60, 1)} min."
                if retry_sec and retry_sec >= 60
                else ""
            )
            return (
                "daily_quota",
                AIErrorCode.FREE_QUOTA_EXHAUSTED,
                retry_sec,
                (
                    f"{label} free-tier daily quota (RPD/TPD) is exhausted.{reset_hint} "
                    "Automatic paid fallback is disabled; wait for daily reset or switch manually to Ollama."
                ),
            )

        wait_note = f" Retry in ~{retry_sec:.1f}s." if retry_sec is not None else ""
        model_label = f" on '{model_id}'" if model_id else ""

        if status_code == 413 or any(
            m in lowered_msg for m in ("too large", "tokens per minute", "tpm", "request size")
        ):
            cap = headers_info.get("limit_tokens")
            cap_note = f" ({cap} TPM cap)" if cap else ""
            if status_code == 413 or "too large" in lowered_msg:
                return (
                    "tpm",
                    AIErrorCode.RATE_LIMIT_EXCEEDED,
                    retry_sec,
                    (
                        f"{label} request exceeded per-minute token limit (TPM){model_label}{cap_note}. "
                        "Shorten the prompt or context, or switch manually to Ollama."
                    ),
                )
            return (
                "tpm",
                AIErrorCode.RATE_LIMIT_EXCEEDED,
                retry_sec,
                (
                    f"{label} token-per-minute (TPM) limit reached{model_label}{cap_note}.{wait_note} "
                    "Wait briefly before retrying or switch manually to Ollama."
                ),
            )

        if any(m in lowered_msg for m in ("requests per minute", "rpm", "too many requests")):
            cap = headers_info.get("limit_requests")
            cap_note = f" ({cap} req cap)" if cap else ""
            return (
                "rpm",
                AIErrorCode.RATE_LIMIT_EXCEEDED,
                retry_sec,
                (
                    f"{label} request-per-minute (RPM) limit exceeded{model_label}{cap_note}.{wait_note} "
                    "Wait briefly before retrying or switch manually to Ollama."
                ),
            )

        if model_id and "model" in lowered_msg:
            return (
                "model_limit",
                AIErrorCode.RATE_LIMIT_EXCEEDED,
                retry_sec,
                (
                    f"{label} model capacity or concurrency limit reached{model_label}.{wait_note} "
                    "Wait briefly before retrying or switch models."
                ),
            )

        return (
            "rate_limit",
            AIErrorCode.RATE_LIMIT_EXCEEDED,
            retry_sec,
            f"{label} rate limit exceeded.{wait_note} Wait briefly before retrying or switch manually to Ollama.",
        )

    def _map_http_error(
        self,
        status_code: int,
        body_text: str,
        *,
        model_id: str | None = None,
        headers: httpx2.Headers | None = None,
    ) -> AIProviderError:
        upstream_code, upstream_msg = self._extract_error_message(body_text)
        lowered = f"{upstream_code} {upstream_msg}".lower()
        secrets = self._secrets()
        pid = self.profile.provider_id
        label = self.profile.display_label
        headers_info = _extract_safe_rate_limit_headers(headers) if headers is not None else {}
        if headers_info:
            self.last_rate_limit_details = headers_info

        if status_code == 402 or (
            status_code == 403
            and any(
                marker in lowered
                for marker in (
                    "billing",
                    "payment",
                    "paid",
                    "add credits",
                    "insufficient credits",
                    "spend limit",
                    "credit limit",
                )
            )
        ):
            return AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"{label} rejected this request because credits, payment, or a paid tier is required. "
                "Paid usage is blocked by the zero-cost policy unless explicitly permitted.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 401:
            return AIProviderError(
                AIErrorCode.AUTHENTICATION_FAILED,
                f"{label} authentication failed (invalid, expired, or revoked API key). Verify your key in Settings.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 403:
            return AIProviderError(
                AIErrorCode.AUTHENTICATION_FAILED,
                f"{label} denied access (HTTP 403): {upstream_msg or 'Key permissions or provider policy blocked this request.'}",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 408:
            return AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"{label} upstream request timed out (HTTP 408){' for model ' + repr(model_id) if model_id else ''}.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 404 or (
            status_code == 400
            and any(
                m in lowered
                for m in ("does not exist", "decommissioned", "deprecated", "no endpoints found", "not found")
            )
        ):
            return AIProviderError(
                AIErrorCode.MODEL_NOT_FOUND,
                f"{label} model '{model_id or 'requested'}' was not found, has no endpoints, or has been deprecated upstream.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 400 and any(
            m in lowered
            for m in (
                "unsupported",
                "not support",
                "unknown parameter",
                "is not enabled",
                "extra_forbidden",
                "response_format",
                "structured_outputs",
            )
        ):
            return AIProviderError(
                AIErrorCode.UNSUPPORTED_CAPABILITY,
                f"{label} model '{model_id or 'selected'}' does not support the requested parameter or feature: {upstream_msg or 'HTTP 400.'}",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=secrets,
            )

        if status_code == 413 and not any(m in lowered for m in ("tpm", "tokens per minute", "rate_limit")):
            return AIProviderError(
                AIErrorCode.UNSUPPORTED_CAPABILITY,
                f"{label} rejected request because payload or context exceeded size limits (HTTP 413). "
                "Shorten your prompt or conversation context.",
                provider_id=pid,
                model_id=model_id,
                details={"error_subtype": "request_too_large"},
                secrets_to_scrub=secrets,
            )

        if status_code in {413, 429} or "rate_limit" in lowered or "too many requests" in lowered:
            kind, err_code, retry_sec, msg = self._classify_rate_limit(
                status_code,
                lowered,
                headers_info,
                model_id=model_id,
            )
            details: dict[str, Any] = {"rate_limit_kind": kind}
            if retry_sec is not None:
                rounded_retry = round(retry_sec, 2)
                details["retry_after_seconds"] = rounded_retry
                details["cooldown_until"] = (
                    utc_now() + timedelta(seconds=rounded_retry)
                ).isoformat()
            if headers_info:
                details["rate_limit_details"] = headers_info
            return AIProviderError(
                err_code,
                msg,
                provider_id=pid,
                model_id=model_id,
                details=details,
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
        details: dict[str, Any] = {
            "supports_system_instruction": True,
            "tier_status": "free_tier_eligible",
        }
        if self.profile.default_tier_note:
            details["tier_note"] = self.profile.default_tier_note
        if wire.owned_by:
            details["owned_by"] = wire.owned_by
        if wire.max_completion_tokens is not None:
            details["output_token_limit"] = wire.max_completion_tokens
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
        effective_temp = (
            request.temperature if request.temperature is not None else self.default_temperature
        )
        effective_max_tokens = (
            request.max_tokens if request.max_tokens is not None else self.default_max_tokens
        )
        if effective_temp is not None:
            payload["temperature"] = effective_temp
        if effective_max_tokens is not None:
            payload["max_tokens"] = effective_max_tokens
        if request.response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _should_retry_429(
        self,
        resp: httpx2.Response,
        *,
        attempt: int,
        model_id: str | None,
    ) -> float | None:
        if resp.status_code != 429 or attempt >= self.profile.max_rate_limit_retries:
            return None
        mapped = self._map_http_error(
            resp.status_code,
            resp.text,
            model_id=model_id,
            headers=resp.headers,
        )
        if mapped.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED:
            return None
        retry_after = None
        if isinstance(mapped.details, dict):
            raw_ra = mapped.details.get("retry_after_seconds")
            if isinstance(raw_ra, int | float):
                retry_after = float(raw_ra)
        if retry_after is not None and retry_after > self.profile.max_retry_wait_seconds:
            return None
        base_delay = (
            retry_after
            if retry_after is not None
            else self.profile.retry_backoff_base_seconds * (2**attempt)
        )
        jitter = random.uniform(0.05, 0.25)
        return min(self.profile.max_retry_wait_seconds, max(0.05, base_delay + jitter))

    def _should_retry_transient(
        self,
        resp: httpx2.Response,
        *,
        attempt: int,
    ) -> float | None:
        """Bounded retry only for transient timeout/5xx upstream failures; never retry 401/402/403/404/413."""
        if resp.status_code not in {408, 500, 502, 503, 504}:
            return None
        if attempt >= self.profile.max_transient_retries:
            return None
        retry_after = _parse_retry_after_header(resp.headers.get("retry-after"))
        if retry_after is not None and retry_after > self.profile.max_retry_wait_seconds:
            return None
        base_delay = (
            retry_after
            if retry_after is not None
            else self.profile.retry_backoff_base_seconds * (2**attempt)
        )
        jitter = random.uniform(0.05, 0.25)
        return min(self.profile.max_retry_wait_seconds, max(0.05, base_delay + jitter))

    async def _get_or_post_with_retry(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
        model_id: str | None = None,
    ) -> httpx2.Response:
        pid = self.profile.provider_id
        label = self.profile.display_label
        total_attempts = 1 + max(0, self.profile.max_rate_limit_retries, self.profile.max_transient_retries)
        async with self._build_client(timeout_seconds=timeout_seconds) as client:
            for attempt in range(total_attempts):
                try:
                    resp = (
                        await client.get(path)
                        if method == "GET"
                        else await client.post(path, json=json_body)
                    )
                except asyncio.CancelledError:
                    raise
                except AIProviderError:
                    raise
                except httpx2.ConnectTimeout as exc:
                    raise AIProviderError(
                        AIErrorCode.REQUEST_TIMEOUT,
                        f"Connection to {label} API timed out after {self.connect_timeout_seconds:g}s.",
                        provider_id=pid,
                        model_id=model_id,
                        secrets_to_scrub=self._secrets(),
                    ) from exc
                except httpx2.TimeoutException as exc:
                    raise AIProviderError(
                        AIErrorCode.REQUEST_TIMEOUT,
                        f"{label} request timed out{' for model ' + repr(model_id) if model_id else ''}.",
                        provider_id=pid,
                        model_id=model_id,
                        secrets_to_scrub=self._secrets(),
                    ) from exc
                except httpx2.TransportError as exc:
                    raise AIProviderError(
                        AIErrorCode.CONNECTION_FAILED,
                        f"Unable to connect to {label} API. Check internet access.",
                        provider_id=pid,
                        model_id=model_id,
                        secrets_to_scrub=self._secrets(),
                    ) from exc

                headers_info = _extract_safe_rate_limit_headers(resp.headers)
                if headers_info:
                    self.last_rate_limit_details = headers_info

                wait_s = self._should_retry_429(resp, attempt=attempt, model_id=model_id)
                if wait_s is None:
                    wait_s = self._should_retry_transient(resp, attempt=attempt)
                if wait_s is not None:
                    await asyncio.sleep(wait_s)
                    continue
                return resp

        raise AIProviderError(
            AIErrorCode.RATE_LIMIT_EXCEEDED,
            f"{label} rate limit exceeded after retries.",
            provider_id=pid,
            model_id=model_id,
            secrets_to_scrub=self._secrets(),
        )

    def _parse_bounded_json(
        self,
        raw_bytes: bytes,
        *,
        context: str,
        model_id: str | None = None,
    ) -> Any:
        pid = self.profile.provider_id
        label = self.profile.display_label
        if len(raw_bytes) > OPENAI_COMPAT_MAX_RESPONSE_BYTES:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"{label} {context} response exceeded the {OPENAI_COMPAT_MAX_RESPONSE_BYTES} byte limit.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=self._secrets(),
            )
        try:
            return json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"{label} returned malformed JSON from {context}.",
                provider_id=pid,
                model_id=model_id,
                secrets_to_scrub=self._secrets(),
            ) from exc

    async def list_models(self) -> tuple[list[AIModelInfo], int]:
        """Retrieve and filter upstream models strictly to eligible free/chat models."""
        pid = self.profile.provider_id
        label = self.profile.display_label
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

        if self.profile.default_model:
            eligible.sort(
                key=lambda m: (0 if m.id == self.profile.default_model else 1, m.id.lower())
            )
        else:
            eligible.sort(
                key=lambda m: (0 if (m.context_window or 0) >= 32768 else 1, m.id.lower())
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
                note += f"; {excluded} non-chat/paid model(s) hidden"
            details: dict[str, Any] = {
                "eligible_models": [m.id for m in models],
                "excluded_non_free_models": excluded,
            }
            if self.last_rate_limit_details:
                details["rate_limit_details"] = self.last_rate_limit_details
            return AIConnectionTestResult(
                provider_id=self.profile.provider_id,
                success=True,
                status=ProviderConnectionStatus.CONNECTED,
                message=f"Connected to {self.profile.display_label} ({note}).",
                latency_ms=latency_ms,
                available_models_count=len(models),
                tested_at=tested_at,
                details=details,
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
                provider_id=self.profile.provider_id,
                success=False,
                status=conn_status,
                message=exc.message,
                latency_ms=latency_ms,
                available_models_count=0,
                tested_at=tested_at,
                details=err_details,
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

        resp = await self._get_or_post_with_retry(
            "POST",
            "/chat/completions",
            json_body=payload,
            timeout_seconds=request.timeout_seconds,
            model_id=normalized_model,
        )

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
        if not raw_content.strip() and choice.finish_reason == "length" and choice.message.reasoning:
            raise AIProviderError(
                AIErrorCode.INVALID_RESPONSE,
                f"{label} model '{normalized_model}' exhausted max_tokens on internal reasoning before producing "
                "final answer text. Increase Max Output Tokens or choose another model.",
                provider_id=pid,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            )
        usage = parsed.usage
        latency_ms = (time.perf_counter() - started) * 1000
        raw_meta = (
            {"rate_limit_details": self.last_rate_limit_details}
            if self.last_rate_limit_details
            else {}
        )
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
            raw_metadata=raw_meta,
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
                headers_info = _extract_safe_rate_limit_headers(resp.headers)
                if headers_info:
                    self.last_rate_limit_details = headers_info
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
                                provider_id=pid,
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
                            f"{label} emitted malformed SSE chunk while streaming.",
                            provider_id=pid,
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
                            f"{label} streaming output exceeded the {OPENAI_COMPAT_MAX_STREAM_CHARS} character limit.",
                            provider_id=pid,
                            model_id=normalized_model,
                            secrets_to_scrub=self._secrets(),
                        )

                    emitted_any = True
                    yield AIStreamChunk(
                        provider_id=pid,
                        model=last_model,
                        delta=delta_text,
                        done=False,
                        finish_reason=None,
                        usage=None,
                    )

                if not emitted_any:
                    raise AIProviderError(
                        AIErrorCode.INVALID_RESPONSE,
                        f"{label} stream ended without emitting any chunks.",
                        provider_id=pid,
                        model_id=normalized_model,
                        secrets_to_scrub=self._secrets(),
                    )
                if not done_emitted:
                    done_emitted = True
                    yield AIStreamChunk(
                        provider_id=pid,
                        model=last_model,
                        delta="",
                        done=True,
                        finish_reason=pending_finish_reason or "stop",
                        usage=pending_usage,
                    )
        except asyncio.CancelledError:
            raise
        except AIProviderError:
            raise
        except httpx2.ConnectTimeout as exc:
            raise AIProviderError(
                AIErrorCode.REQUEST_TIMEOUT,
                f"Connection to {label} stream timed out for model '{normalized_model}'.",
                provider_id=pid,
                model_id=normalized_model,
                secrets_to_scrub=self._secrets(),
            ) from exc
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
