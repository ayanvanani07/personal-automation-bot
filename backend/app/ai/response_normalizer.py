"""Normalization helpers for AI provider text and structured JSON responses."""

import json
import re
from typing import Any, Literal

from app.ai.exceptions import AIProviderError
from app.ai.models import AIGenerationResult, AIUsageStats
from app.core.constants import AIErrorCode

_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*\n(?P<body>.*)\n```$", re.DOTALL | re.IGNORECASE)


def parse_structured_json_output(
    raw_text: str,
    *,
    provider_id: str,
    model_id: str,
) -> dict[str, Any] | list[Any]:
    """Parse and validate structured JSON returned by a provider."""
    stripped = raw_text.strip()
    fence_match = _JSON_FENCE_RE.match(stripped)
    candidate = fence_match.group("body").strip() if fence_match else stripped

    if not candidate:
        raise AIProviderError(
            AIErrorCode.INVALID_RESPONSE,
            "Provider returned an empty body when JSON output was requested.",
            provider_id=provider_id,
            model_id=model_id,
        )

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise AIProviderError(
            AIErrorCode.INVALID_RESPONSE,
            f"Provider returned invalid JSON for structured output: {exc.msg}.",
            provider_id=provider_id,
            model_id=model_id,
        ) from exc

    if not isinstance(parsed, (dict, list)):
        raise AIProviderError(
            AIErrorCode.INVALID_RESPONSE,
            "Structured JSON response must be a JSON object or array.",
            provider_id=provider_id,
            model_id=model_id,
        )
    return parsed


def normalize_generation_result(
    *,
    provider_id: str,
    model: str,
    raw_content: str,
    response_format: Literal["text", "json"],
    finish_reason: str | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
    latency_ms: float = 0.0,
    raw_metadata: dict[str, Any] | None = None,
) -> AIGenerationResult:
    """Normalize provider completion payloads into an AIGenerationResult."""
    normalized_text = raw_content.strip()
    structured: dict[str, Any] | list[Any] | None = None

    if response_format == "json":
        structured = parse_structured_json_output(
            normalized_text,
            provider_id=provider_id,
            model_id=model,
        )

    computed_total = total_tokens
    if computed_total is None and (prompt_tokens is not None or completion_tokens is not None):
        computed_total = (prompt_tokens or 0) + (completion_tokens or 0)

    return AIGenerationResult(
        provider_id=provider_id,
        model=model,
        content=normalized_text,
        structured_output=structured,
        finish_reason=finish_reason,
        usage=AIUsageStats(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=computed_total,
        ),
        latency_ms=round(latency_ms, 2),
        raw_metadata=raw_metadata or {},
    )
