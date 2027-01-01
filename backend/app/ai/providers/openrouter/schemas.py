"""OpenRouter catalog parsing and capability/pricing metadata helpers."""

from __future__ import annotations

from typing import Any

from app.ai.configuration import (
    OPENROUTER_PRICING_STATUS_FREE,
    OPENROUTER_PRICING_STATUS_PAID,
    OPENROUTER_PRICING_STATUS_UNVERIFIED,
    OPENROUTER_PROVIDER_ID,
    classify_openrouter_model_pricing,
    format_openrouter_pricing_summary,
)
from app.ai.models import AIModelInfo
from app.ai.providers.openai_compat import OpenAICompatModelWire

_OPENROUTER_TIER_NOTE = (
    "Free OpenRouter models ($0 prompt & completion) are subject to free-tier RPM/RPD caps "
    "and upstream capacity limits; pricing is verified dynamically from /api/v1/models."
)


def _extract_modalities(wire: OpenAICompatModelWire) -> tuple[list[str], list[str]]:
    arch = wire.architecture if isinstance(wire.architecture, dict) else {}
    raw_in = arch.get("input_modalities")
    raw_out = arch.get("output_modalities")

    in_mods = [str(m).strip().lower() for m in raw_in if isinstance(m, str) and m.strip()] if isinstance(raw_in, list) else []
    out_mods = [str(m).strip().lower() for m in raw_out if isinstance(m, str) and m.strip()] if isinstance(raw_out, list) else []

    if not in_mods and not out_mods and isinstance(arch.get("modality"), str):
        parts = str(arch["modality"]).split("->", 1)
        if parts[0].strip():
            in_mods = [s.strip().lower() for s in parts[0].split("+") if s.strip()]
        if len(parts) > 1 and parts[1].strip():
            out_mods = [s.strip().lower() for s in parts[1].split("+") if s.strip()]

    return in_mods or ["text"], out_mods or ["text"]


def build_openrouter_model_info(
    wire: OpenAICompatModelWire,
    *,
    free_models_only: bool = True,
) -> AIModelInfo:
    """Convert an OpenRouter /models wire item into an enriched, strictly verified AIModelInfo."""
    pricing = dict(wire.pricing) if isinstance(wire.pricing, dict) else None
    pricing_status, pricing_reason = classify_openrouter_model_pricing(wire.id, pricing)
    pricing_summary = format_openrouter_pricing_summary(pricing_status, pricing)

    is_available = wire.active is not False
    if not is_available:
        is_selectable = False
        blocked_reason: str | None = "Model is marked unavailable upstream."
    elif pricing_status == OPENROUTER_PRICING_STATUS_UNVERIFIED:
        is_selectable = False
        blocked_reason = pricing_reason
    elif pricing_status == OPENROUTER_PRICING_STATUS_PAID and free_models_only:
        is_selectable = False
        blocked_reason = (
            "Paid model blocked while Free Models Only mode is active. "
            "Confirm paid model access in Settings only if you intend to use OpenRouter credits."
        )
    else:
        is_selectable = True
        blocked_reason = None

    top_provider = wire.top_provider if isinstance(wire.top_provider, dict) else {}
    context_window = (
        wire.context_window
        or wire.context_length
        or (int(top_provider["context_length"]) if isinstance(top_provider.get("context_length"), int) else None)
    )
    output_limit = wire.max_completion_tokens
    if output_limit is None and isinstance(top_provider.get("max_completion_tokens"), int):
        output_limit = int(top_provider["max_completion_tokens"])

    in_modalities, out_modalities = _extract_modalities(wire)

    raw_params = wire.supported_parameters
    supported_params = (
        [str(p).strip().lower() for p in raw_params if isinstance(p, str) and p.strip()]
        if isinstance(raw_params, list)
        else None
    )
    supports_tool_calling: bool | None = (
        ("tools" in supported_params or "tool_choice" in supported_params)
        if supported_params is not None
        else None
    )
    supports_structured_output = (
        ("response_format" in supported_params or "structured_outputs" in supported_params)
        if supported_params is not None
        else True
    )
    supports_streaming = True
    if supported_params is not None and "stream" in supported_params:
        supports_streaming = True

    owner = wire.owned_by or (wire.id.split("/", 1)[0] if "/" in wire.id else "openrouter")

    details: dict[str, Any] = {
        "supports_system_instruction": True,
        "owned_by": owner,
        "provider_owner": owner,
        "pricing_status": pricing_status,
        "pricing_summary": pricing_summary,
        "tier_status": pricing_status,
        "tier_note": _OPENROUTER_TIER_NOTE,
        "is_available": is_available,
        "availability_status": "available" if is_available else "unavailable",
        "is_selectable": is_selectable,
        "input_modalities": in_modalities,
        "output_modalities": out_modalities,
    }
    if pricing is not None:
        details["pricing"] = pricing
    if pricing_reason:
        details["pricing_reason"] = pricing_reason
    if blocked_reason:
        details["blocked_reason"] = blocked_reason
    if output_limit is not None:
        details["output_token_limit"] = output_limit
    if supported_params is not None:
        details["supported_parameters"] = supported_params
    if supports_tool_calling is not None:
        details["supports_tool_calling"] = supports_tool_calling
    if wire.canonical_slug:
        details["canonical_slug"] = wire.canonical_slug

    return AIModelInfo(
        id=wire.id,
        name=wire.name or wire.id,
        provider_id=OPENROUTER_PROVIDER_ID,
        description=wire.description,
        context_window=context_window,
        is_free_tier_verified=(pricing_status == OPENROUTER_PRICING_STATUS_FREE),
        supports_streaming=supports_streaming,
        supports_structured_output=supports_structured_output,
        details=details,
    )


def catalog_entry_to_cached_dict(model: AIModelInfo) -> dict[str, Any]:
    """Serialize an AIModelInfo into compact internal catalog metadata for DB caching."""
    details = dict(model.details or {})
    return {
        "id": model.id,
        "name": model.name,
        "context_window": model.context_window,
        "is_free_tier_verified": model.is_free_tier_verified,
        "supports_streaming": model.supports_streaming,
        "supports_structured_output": model.supports_structured_output,
        "pricing_status": details.get("pricing_status", OPENROUTER_PRICING_STATUS_UNVERIFIED),
        "pricing": details.get("pricing"),
        "pricing_summary": details.get("pricing_summary"),
        "pricing_reason": details.get("pricing_reason"),
        "is_available": bool(details.get("is_available", True)),
        "owned_by": details.get("owned_by"),
        "output_token_limit": details.get("output_token_limit"),
        "input_modalities": details.get("input_modalities"),
        "output_modalities": details.get("output_modalities"),
        "supports_tool_calling": details.get("supports_tool_calling"),
        "supported_parameters": details.get("supported_parameters"),
    }


def cached_dict_to_model_info(
    raw: dict[str, Any],
    *,
    free_models_only: bool = True,
) -> AIModelInfo | None:
    """Rehydrate cached catalog metadata into an AIModelInfo instance."""
    model_id = str(raw.get("id") or "").strip()
    if not model_id:
        return None
    pricing_status = str(raw.get("pricing_status") or OPENROUTER_PRICING_STATUS_UNVERIFIED)
    is_available = bool(raw.get("is_available", True))
    if not is_available:
        is_selectable = False
        blocked_reason: str | None = "Model is marked unavailable upstream."
    elif pricing_status == OPENROUTER_PRICING_STATUS_UNVERIFIED:
        is_selectable = False
        blocked_reason = str(
            raw.get("pricing_reason")
            or "Pricing metadata is missing or ambiguous; model cannot be verified as free."
        )
    elif pricing_status == OPENROUTER_PRICING_STATUS_PAID and free_models_only:
        is_selectable = False
        blocked_reason = "Paid model blocked while Free Models Only mode is active."
    else:
        is_selectable = True
        blocked_reason = None

    details: dict[str, Any] = {
        "supports_system_instruction": True,
        "owned_by": raw.get("owned_by"),
        "pricing_status": pricing_status,
        "pricing": raw.get("pricing"),
        "pricing_summary": raw.get("pricing_summary"),
        "pricing_reason": raw.get("pricing_reason"),
        "is_available": is_available,
        "availability_status": "available" if is_available else "unavailable",
        "is_selectable": is_selectable,
        "blocked_reason": blocked_reason,
        "output_token_limit": raw.get("output_token_limit"),
        "input_modalities": raw.get("input_modalities") or ["text"],
        "output_modalities": raw.get("output_modalities") or ["text"],
        "supports_tool_calling": raw.get("supports_tool_calling"),
        "supported_parameters": raw.get("supported_parameters"),
    }
    return AIModelInfo(
        id=model_id,
        name=str(raw.get("name") or model_id),
        provider_id=OPENROUTER_PROVIDER_ID,
        context_window=raw.get("context_window") if isinstance(raw.get("context_window"), int) else None,
        is_free_tier_verified=(pricing_status == OPENROUTER_PRICING_STATUS_FREE),
        supports_streaming=bool(raw.get("supports_streaming", True)),
        supports_structured_output=bool(raw.get("supports_structured_output", True)),
        details=details,
    )
