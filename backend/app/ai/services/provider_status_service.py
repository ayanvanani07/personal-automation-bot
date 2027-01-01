"""Provider configuration, status reporting, disconnect lifecycle, and credential wiring service."""

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.ai.configuration import (
    AI_SETTING_ALLOW_CLOUD,
    AI_SETTING_CLOUD_FALLBACK_ENABLED,
    AI_SETTING_CLOUD_FALLBACK_PROVIDER,
    AI_SETTING_SELECTED_MODEL,
    AI_SETTING_SELECTED_PROVIDER,
    AI_SETTING_STREAM_BY_DEFAULT,
    AI_SETTING_TEMPERATURE,
    AI_SETTING_TIMEOUT_SECONDS,
    GEMINI_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    GEMINI_PROVIDER_ID,
    GROQ_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    GROQ_PROVIDER_ID,
    INTERNAL_PROVIDER_CONFIG_KEYS,
    OLLAMA_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    OLLAMA_PROVIDER_ID,
    OPENROUTER_DEFAULT_CONNECT_TIMEOUT_SECONDS,
    OPENROUTER_PRICING_STATUS_FREE,
    OPENROUTER_PRICING_STATUS_UNVERIFIED,
    OPENROUTER_PROVIDER_ID,
    PROVIDER_DEFAULT_MODELS,
    PROVIDER_SPEC_BY_ID,
    assert_safe_provider_configuration,
    classify_gemini_model_tier,
    is_gemini_model_free_tier_verified,
    is_groq_chat_model,
    is_ollama_local_model_tag,
    is_openrouter_model_free_tier_verified,
    validate_gemini_base_url,
    validate_groq_base_url,
    validate_http_base_url,
    validate_ollama_base_url,
    validate_openrouter_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import QUALIFYING_FREE_PRICING_CATEGORIES
from app.ai.provider_factory import verify_persisted_row_free_eligible
from app.ai.provider_manager import AIProviderManager
from app.ai.providers.ollama.client import detect_ollama_installation
from app.ai.schemas import (
    AIConfigurationResponse,
    AIConfigurationUpdateRequest,
    AIProviderPatchRequest,
    AIProviderStatusResponse,
)
from app.core.constants import (
    AIErrorCode,
    LogLevel,
    ProviderConnectionStatus,
    ProviderPricingCategory,
    ProviderType,
    SettingValueType,
)
from app.core.exceptions import DomainValidationError
from app.core.logging import redact_sensitive_text
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.ai_provider import AIProviderConfig
from app.schemas.settings import SettingPutRequest
from app.security.audit_manager import AuditManager
from app.services import settings_service
from app.utils.datetime_utils import utc_now

_audit_manager = AuditManager()


def _parse_optional_iso(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return datetime.fromisoformat(raw.strip())
    except ValueError:
        return None


def get_provider_state_revision(row: AIProviderConfig) -> int:
    """Return monotonic server-side state revision for concurrency race detection."""
    cfg = row.configuration or {}
    raw = cfg.get("state_revision", 0)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _bump_state_revision(cfg: dict[str, object]) -> None:
    raw = cfg.get("state_revision", 0)
    try:
        current = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        current = 0
    cfg["state_revision"] = current + 1


def record_provider_probe_state(
    row: AIProviderConfig,
    *,
    success: bool,
    status: ProviderConnectionStatus,
    message: str,
    now: datetime | None = None,
    clear_history: bool = False,
    clear_user_disconnected: bool = False,
    installed_models: list[str] | None = None,
    ollama_installed: bool | None = None,
    rate_limit_state: str | None = None,
    rate_limit_kind: str | None = None,
    retry_after_seconds: float | None = None,
    cooldown_until: str | None = None,
    rate_limit_details: dict[str, object] | None = None,
    catalog_by_id: dict[str, dict[str, object]] | None = None,
    catalog_fetched_at: str | None = None,
) -> None:
    """Persist safe connection status, last successful timestamp, rate-limit telemetry, and redacted error."""
    ts = now or utc_now()
    safe_msg = redact_sensitive_text(message)
    cfg = dict(row.configuration or {})
    if clear_user_disconnected:
        cfg.pop("user_disconnected", None)
    if clear_history:
        for key in (
            "last_connected_at",
            "last_error",
            "last_error_at",
            "installed_models",
            "rate_limit_state",
            "rate_limit_kind",
            "retry_after_seconds",
            "cooldown_until",
            "rate_limit_details",
            "openrouter_models_catalog",
            "openrouter_catalog_fetched_at",
        ):
            cfg.pop(key, None)
    elif success:
        cfg["last_connected_at"] = ts.isoformat()
        cfg.pop("last_error", None)
        cfg.pop("last_error_at", None)
        cfg["rate_limit_state"] = rate_limit_state or "ok"
        cfg.pop("rate_limit_kind", None)
        cfg.pop("retry_after_seconds", None)
        cfg.pop("cooldown_until", None)
    else:
        cfg["last_error"] = safe_msg
        cfg["last_error_at"] = ts.isoformat()
        if rate_limit_state is not None:
            cfg["rate_limit_state"] = rate_limit_state
        if rate_limit_kind is not None:
            cfg["rate_limit_kind"] = rate_limit_kind
        else:
            cfg.pop("rate_limit_kind", None)
        if retry_after_seconds is not None:
            cfg["retry_after_seconds"] = retry_after_seconds
        else:
            cfg.pop("retry_after_seconds", None)
        if cooldown_until is not None:
            cfg["cooldown_until"] = cooldown_until
        else:
            cfg.pop("cooldown_until", None)

    if rate_limit_details is not None and not clear_history:
        cfg["rate_limit_details"] = dict(rate_limit_details)
    if installed_models is not None and not clear_history:
        cfg["installed_models"] = list(installed_models)
    if catalog_by_id is not None and not clear_history:
        cfg["openrouter_models_catalog"] = dict(catalog_by_id)
    if catalog_fetched_at is not None and not clear_history:
        cfg["openrouter_catalog_fetched_at"] = catalog_fetched_at
    if ollama_installed is not None:
        cfg["ollama_installed"] = bool(ollama_installed)

    row.is_available = success
    row.connection_status = status.value
    row.connection_message = safe_msg
    row.configuration = cfg or None
    if not clear_history:
        row.last_tested_at = ts
    row.updated_at = ts


def record_provider_failure_from_error(
    db: Session,
    row: AIProviderConfig,
    exc: AIProviderError,
    *,
    event_manager: EventManager | None = None,
) -> None:
    """Persist provider health and rate-limit/cooldown telemetry after a failed call cleanly."""
    now = utc_now()
    err_details = exc.details if isinstance(exc.details, dict) else {}
    raw_kind = str(err_details["rate_limit_kind"]) if err_details.get("rate_limit_kind") else None
    raw_retry = err_details.get("retry_after_seconds")
    retry_after = float(raw_retry) if isinstance(raw_retry, int | float) else None
    cooldown_until = (
        str(err_details["cooldown_until"]) if err_details.get("cooldown_until") else None
    )
    rl_details = (
        dict(err_details["rate_limit_details"])
        if isinstance(err_details.get("rate_limit_details"), dict)
        else None
    )

    if exc.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED:
        record_provider_probe_state(
            row,
            success=False,
            status=ProviderConnectionStatus.QUOTA_EXHAUSTED,
            message=exc.message,
            now=now,
            rate_limit_state="quota_exhausted",
            rate_limit_kind=raw_kind or "daily_quota",
            retry_after_seconds=retry_after,
            cooldown_until=cooldown_until,
            rate_limit_details=rl_details,
        )
        db.commit()
        if event_manager is not None:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_QUOTA_EXHAUSTED,
                {"provider_id": row.provider_id, "status": row.connection_status},
            )
    elif exc.ai_error_code == AIErrorCode.RATE_LIMIT_EXCEEDED:
        rl_state = "cooldown" if cooldown_until else "rate_limited"
        record_provider_probe_state(
            row,
            success=False,
            status=ProviderConnectionStatus.ERROR,
            message=exc.message,
            now=now,
            rate_limit_state=rl_state,
            rate_limit_kind=raw_kind or "rate_limit",
            retry_after_seconds=retry_after,
            cooldown_until=cooldown_until,
            rate_limit_details=rl_details,
        )
        db.commit()
        if event_manager is not None:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_STATUS_CHANGED,
                {"provider_id": row.provider_id, "status": row.connection_status},
            )
    elif exc.ai_error_code in {AIErrorCode.CONNECTION_FAILED, AIErrorCode.PROVIDER_UNAVAILABLE}:
        record_provider_probe_state(
            row,
            success=False,
            status=ProviderConnectionStatus.DISCONNECTED,
            message=exc.message,
            now=now,
        )
        db.commit()
        if event_manager is not None:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_CONNECTION_FAILED,
                {
                    "provider_id": row.provider_id,
                    "status": row.connection_status,
                    "error_code": exc.ai_error_code.value,
                },
            )
    else:
        if (
            exc.ai_error_code in {AIErrorCode.MODEL_NOT_FOUND, AIErrorCode.MODEL_NOT_AVAILABLE}
            and exc.model_id
            and row.selected_model == exc.model_id
        ):
            cfg = dict(row.configuration or {})
            installed = cfg.get("installed_models")
            if isinstance(installed, list) and exc.model_id in installed:
                cfg["installed_models"] = [m for m in installed if m != exc.model_id]
                row.configuration = cfg
        record_provider_probe_state(
            row,
            success=False,
            status=ProviderConnectionStatus.ERROR,
            message=exc.message,
            now=now,
        )
        db.commit()
        if event_manager is not None:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_STATUS_CHANGED,
                {"provider_id": row.provider_id, "status": row.connection_status},
            )


def record_provider_success_metadata(
    db: Session,
    row: AIProviderConfig,
    raw_metadata: dict[str, object] | None = None,
) -> None:
    """Clear stale cooldown errors and update rate-limit headers after successful generation."""
    now = utc_now()
    cfg = dict(row.configuration or {})
    had_error = bool(
        cfg.get("last_error")
        or cfg.get("cooldown_until")
        or cfg.get("rate_limit_state") not in {None, "ok"}
        or not row.is_available
    )
    rl_details = (
        dict(raw_metadata["rate_limit_details"])
        if isinstance(raw_metadata, dict) and isinstance(raw_metadata.get("rate_limit_details"), dict)
        else None
    )
    if not had_error and rl_details is None:
        return

    cfg["last_connected_at"] = now.isoformat()
    cfg["rate_limit_state"] = "ok"
    cfg.pop("last_error", None)
    cfg.pop("last_error_at", None)
    cfg.pop("rate_limit_kind", None)
    cfg.pop("retry_after_seconds", None)
    cfg.pop("cooldown_until", None)
    if rl_details is not None:
        cfg["rate_limit_details"] = rl_details
    row.configuration = cfg
    row.is_available = True
    row.connection_status = ProviderConnectionStatus.CONNECTED.value
    row.connection_message = f"Verified active response from {row.provider_name}."
    row.last_tested_at = now
    row.updated_at = now
    db.commit()


def auto_select_available_model_if_needed(
    db: Session,
    manager: AIProviderManager,
    row: AIProviderConfig,
    eligible_model_ids: list[str],
) -> None:
    """Persist an active live model automatically when unset or deprecated upstream."""
    if not eligible_model_ids:
        return
    needs_selection = not row.selected_model or (
        row.provider_id in {GEMINI_PROVIDER_ID, GROQ_PROVIDER_ID}
        and row.selected_model not in eligible_model_ids
    )
    if not needs_selection:
        return

    preferred = PROVIDER_DEFAULT_MODELS.get(row.provider_id)
    chosen = preferred if preferred and preferred in eligible_model_ids else eligible_model_ids[0]
    row.selected_model = chosen
    if manager.get_selected_provider_id(db) == row.provider_id:
        settings_service.upsert_setting(
            db,
            AI_SETTING_SELECTED_MODEL,
            SettingPutRequest(
                value=chosen,
                value_type=SettingValueType.STRING,
                description="Selected model ID for active AI provider.",
            ),
        )


def to_provider_status_response(
    row: AIProviderConfig,
    manager: AIProviderManager,
) -> AIProviderStatusResponse:
    """Serialize an AIProviderConfig row safely without leaking secrets."""
    spec = PROVIDER_SPEC_BY_ID.get(row.provider_id)
    pricing = ProviderPricingCategory(row.pricing_category)
    is_free_eligible = (
        pricing in QUALIFYING_FREE_PRICING_CATEGORIES
        and not row.requires_payment_method
        and not row.requires_billing_account
    )
    raw_cfg = dict(row.configuration or {})
    last_connected_at = _parse_optional_iso(raw_cfg.get("last_connected_at"))
    raw_last_error = raw_cfg.get("last_error")
    last_error = redact_sensitive_text(str(raw_last_error)) if isinstance(raw_last_error, str) and raw_last_error else None

    raw_timeout = raw_cfg.get("timeout_seconds")
    try:
        effective_timeout = (
            float(raw_timeout)
            if raw_timeout is not None
            else float(manager.factory.settings.ai_request_timeout_seconds)
        )
    except (TypeError, ValueError):
        effective_timeout = float(manager.factory.settings.ai_request_timeout_seconds)

    raw_connect_timeout = raw_cfg.get("connect_timeout_seconds")
    default_connect_timeout = (
        OLLAMA_DEFAULT_CONNECT_TIMEOUT_SECONDS
        if row.provider_id == OLLAMA_PROVIDER_ID
        else (
            GEMINI_DEFAULT_CONNECT_TIMEOUT_SECONDS
            if row.provider_id == GEMINI_PROVIDER_ID
            else (
                GROQ_DEFAULT_CONNECT_TIMEOUT_SECONDS
                if row.provider_id == GROQ_PROVIDER_ID
                else (
                    OPENROUTER_DEFAULT_CONNECT_TIMEOUT_SECONDS
                    if row.provider_id == OPENROUTER_PROVIDER_ID
                    else None
                )
            )
        )
    )
    try:
        effective_connect_timeout = (
            float(raw_connect_timeout)
            if raw_connect_timeout is not None
            else default_connect_timeout
        )
    except (TypeError, ValueError):
        effective_connect_timeout = default_connect_timeout

    raw_temp = raw_cfg.get("temperature")
    try:
        effective_temp = float(raw_temp) if raw_temp is not None else 0.2
    except (TypeError, ValueError):
        effective_temp = 0.2

    raw_max_tokens = raw_cfg.get("max_tokens")
    try:
        effective_max_tokens = (
            int(raw_max_tokens) if raw_max_tokens is not None and int(raw_max_tokens) > 0 else None
        )
    except (TypeError, ValueError):
        effective_max_tokens = None

    raw_stream = raw_cfg.get("stream_by_default")
    effective_stream = bool(raw_stream) if isinstance(raw_stream, bool) else True

    free_models_only: bool | None = None
    if row.provider_id == OPENROUTER_PROVIDER_ID:
        free_models_only = bool(raw_cfg.get("free_models_only", True))

    installed_models = raw_cfg.get("installed_models")
    raw_catalog = raw_cfg.get("openrouter_models_catalog")
    selected_model_available: bool | None = None
    if row.selected_model:
        if (
            row.provider_id == GEMINI_PROVIDER_ID
            and not is_gemini_model_free_tier_verified(row.selected_model)
        ) or (row.provider_id == GROQ_PROVIDER_ID and not is_groq_chat_model(row.selected_model)):
            selected_model_available = False
        elif row.provider_id == OPENROUTER_PROVIDER_ID and isinstance(raw_catalog, dict):
            cat_entry = raw_catalog.get(row.selected_model)
            if isinstance(cat_entry, dict):
                is_avail = bool(cat_entry.get("is_available", True))
                p_status = str(cat_entry.get("pricing_status") or OPENROUTER_PRICING_STATUS_UNVERIFIED)
                if (
                    not is_avail
                    or p_status == OPENROUTER_PRICING_STATUS_UNVERIFIED
                    or (free_models_only and p_status != OPENROUTER_PRICING_STATUS_FREE)
                ):
                    selected_model_available = False
                else:
                    selected_model_available = True
            else:
                selected_model_available = False
        elif row.provider_id == OPENROUTER_PROVIDER_ID and free_models_only and not is_openrouter_model_free_tier_verified(row.selected_model):
            selected_model_available = False
        elif isinstance(installed_models, list):
            selected_model_available = row.selected_model in installed_models

    ollama_installed: bool | None = None
    if row.provider_id == OLLAMA_PROVIDER_ID:
        if isinstance(raw_cfg.get("ollama_installed"), bool):
            ollama_installed = bool(raw_cfg["ollama_installed"])
        else:
            ollama_installed = detect_ollama_installation()[0]

    cooldown_dt = _parse_optional_iso(raw_cfg.get("cooldown_until"))
    raw_rl_state = raw_cfg.get("rate_limit_state")
    rate_limit_state = str(raw_rl_state) if isinstance(raw_rl_state, str) and raw_rl_state else None
    raw_rl_kind = raw_cfg.get("rate_limit_kind")
    rate_limit_kind = str(raw_rl_kind) if isinstance(raw_rl_kind, str) and raw_rl_kind else None
    raw_retry_after = raw_cfg.get("retry_after_seconds")
    try:
        retry_after_seconds = float(raw_retry_after) if raw_retry_after is not None else None
    except (TypeError, ValueError):
        retry_after_seconds = None
    if cooldown_dt is not None:
        remaining = (cooldown_dt - utc_now()).total_seconds()
        if remaining > 0:
            rate_limit_state = "cooldown"
            retry_after_seconds = round(remaining, 2)
        elif rate_limit_state == "cooldown":
            rate_limit_state = "cooldown_elapsed"
            retry_after_seconds = 0.0
    raw_rl_details = raw_cfg.get("rate_limit_details")
    rate_limit_details = dict(raw_rl_details) if isinstance(raw_rl_details, dict) else None

    public_cfg = {
        k: v for k, v in raw_cfg.items() if k not in INTERNAL_PROVIDER_CONFIG_KEYS
    } or None

    has_api_key = manager.has_provider_credential(row.provider_id)
    effective_conn_status = ProviderConnectionStatus(row.connection_status)
    effective_is_available = row.is_available
    effective_message = row.connection_message
    if row.requires_api_key and not has_api_key:
        effective_is_available = False
        if effective_conn_status == ProviderConnectionStatus.CONNECTED:
            effective_conn_status = ProviderConnectionStatus.UNCONFIGURED
            effective_message = "API key missing from DPAPI vault. Save a valid key to reconnect."
            selected_model_available = False if row.selected_model else None

    return AIProviderStatusResponse(
        provider_id=row.provider_id,
        provider_name=row.provider_name,
        provider_type=ProviderType(row.provider_type),
        pricing_category=pricing,
        requires_api_key=row.requires_api_key,
        requires_payment_method=row.requires_payment_method,
        requires_billing_account=row.requires_billing_account,
        supports_streaming=row.supports_streaming,
        supports_structured_output=row.supports_structured_output,
        is_available=effective_is_available,
        is_enabled=row.is_enabled,
        has_api_key=has_api_key,
        connection_status=effective_conn_status,
        connection_message=effective_message,
        selected_model=row.selected_model,
        configuration=public_cfg,
        free_tier_verified_at=row.free_tier_verified_at,
        free_tier_notes=row.free_tier_notes,
        documentation_url=spec.documentation_url if spec else None,
        last_tested_at=row.last_tested_at,
        last_connected_at=last_connected_at,
        last_error=last_error,
        connect_timeout_seconds=effective_connect_timeout,
        timeout_seconds=effective_timeout,
        temperature=effective_temp,
        max_tokens=effective_max_tokens,
        stream_by_default=effective_stream,
        selected_model_available=selected_model_available,
        ollama_installed=ollama_installed,
        rate_limit_state=rate_limit_state,
        rate_limit_kind=rate_limit_kind,
        retry_after_seconds=retry_after_seconds,
        cooldown_until=cooldown_dt,
        rate_limit_details=rate_limit_details,
        free_models_only=free_models_only,
        is_free_eligible=is_free_eligible,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _validate_provider_model_id(
    provider_id: str,
    model_id: str,
    *,
    configuration: dict[str, Any] | None = None,
    free_models_only_override: bool | None = None,
) -> str:
    cleaned = model_id.strip()
    if not cleaned:
        raise DomainValidationError("Model identifier cannot be empty.")
    if provider_id == GEMINI_PROVIDER_ID:
        tier = classify_gemini_model_tier(cleaned)
        if tier == "deprecated_or_unavailable":
            raise AIProviderError(
                AIErrorCode.MODEL_NOT_AVAILABLE,
                f"Gemini model '{cleaned}' is deprecated or unsupported for generateContent. "
                "Refresh models in Settings and select an available model.",
                provider_id=provider_id,
                model_id=cleaned,
            )
        if tier != "free_tier_eligible":
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Gemini model '{cleaned}' is not on the verified Free Tier allowlist and cannot be selected.",
                provider_id=provider_id,
                model_id=cleaned,
            )
    if provider_id == OLLAMA_PROVIDER_ID and not is_ollama_local_model_tag(cleaned):
        raise AIProviderError(
            AIErrorCode.PAID_PROVIDER_BLOCKED,
            f"Ollama cloud model '{cleaned}' is not permitted; select a local Ollama model tag.",
            provider_id=provider_id,
            model_id=cleaned,
        )
    if provider_id == OPENROUTER_PROVIDER_ID:
        cfg = dict(configuration or {})
        free_only = (
            free_models_only_override
            if free_models_only_override is not None
            else bool(cfg.get("free_models_only", True))
        )
        raw_catalog = cfg.get("openrouter_models_catalog")
        if isinstance(raw_catalog, dict) and raw_catalog:
            matched_entry: dict[str, Any] | None = None
            if cleaned in raw_catalog and isinstance(raw_catalog[cleaned], dict):
                matched_entry = raw_catalog[cleaned]
            else:
                lowered = cleaned.lower()
                for cid, entry in raw_catalog.items():
                    if cid.lower() == lowered and isinstance(entry, dict):
                        matched_entry = entry
                        cleaned = cid
                        break
            if matched_entry is None:
                raise AIProviderError(
                    AIErrorCode.MODEL_NOT_FOUND,
                    f"OpenRouter model '{cleaned}' was not found in the discovered OpenRouter catalog. Refresh Models and pick a listed model.",
                    provider_id=provider_id,
                    model_id=cleaned,
                )
            if not bool(matched_entry.get("is_available", True)):
                raise AIProviderError(
                    AIErrorCode.MODEL_NOT_FOUND,
                    f"OpenRouter model '{cleaned}' is currently marked unavailable upstream.",
                    provider_id=provider_id,
                    model_id=cleaned,
                )
            p_status = str(
                matched_entry.get("pricing_status") or OPENROUTER_PRICING_STATUS_UNVERIFIED
            )
            if p_status == OPENROUTER_PRICING_STATUS_UNVERIFIED:
                raise AIProviderError(
                    AIErrorCode.PAID_PROVIDER_BLOCKED,
                    f"OpenRouter model '{cleaned}' has missing or ambiguous pricing metadata and cannot be selected.",
                    provider_id=provider_id,
                    model_id=cleaned,
                )
            if free_only and p_status != OPENROUTER_PRICING_STATUS_FREE:
                raise AIProviderError(
                    AIErrorCode.PAID_PROVIDER_BLOCKED,
                    f"OpenRouter model '{cleaned}' has non-zero API pricing and is blocked while Free Models Only mode is enabled.",
                    provider_id=provider_id,
                    model_id=cleaned,
                )
            return cleaned

        if free_only and not is_openrouter_model_free_tier_verified(cleaned):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                (
                    f"OpenRouter model '{cleaned}' cannot be verified as a $0 free model yet. "
                    "Connect and Refresh Models first, or confirm paid model access in Settings."
                ),
                provider_id=provider_id,
                model_id=cleaned,
            )
    if provider_id == GROQ_PROVIDER_ID and not is_groq_chat_model(cleaned):
        raise AIProviderError(
            AIErrorCode.MODEL_NOT_AVAILABLE,
            f"Groq model '{cleaned}' is not a supported chat completion model.",
            provider_id=provider_id,
            model_id=cleaned,
        )
    return cleaned


def list_providers(
    db: Session,
    manager: AIProviderManager,
) -> list[AIProviderStatusResponse]:
    """List all registered AI providers merged with persisted DB state."""
    rows = manager.list_provider_rows(db)
    return [to_provider_status_response(row, manager) for row in rows]


def get_provider_status(
    db: Session,
    manager: AIProviderManager,
    provider_id: str,
) -> AIProviderStatusResponse:
    """Retrieve status and metadata for one provider."""
    row = manager.get_provider_row(db, provider_id)
    return to_provider_status_response(row, manager)


def update_provider(
    db: Session,
    manager: AIProviderManager,
    provider_id: str,
    payload: AIProviderPatchRequest,
    *,
    event_manager: EventManager | None = None,
) -> AIProviderStatusResponse:
    """Update provider enablement, safe non-secret config, model, or encrypted credential."""
    row = manager.get_provider_row(db, provider_id)
    verify_persisted_row_free_eligible(row)
    entry = manager.registry.get_entry(row.provider_id)
    fields = payload.model_fields_set
    now = utc_now()

    if payload.clear_api_key and payload.api_key is not None:
        raise DomainValidationError("Cannot both set 'api_key' and 'clear_api_key=true'.")

    if "api_key" in fields and payload.api_key is not None:
        if not row.requires_api_key or not entry.metadata.credential_key:
            raise DomainValidationError(
                f"Provider '{row.provider_id}' operates locally and does not accept API keys."
            )
        trimmed_key = payload.api_key.strip()
        if len(trimmed_key) < 6:
            raise DomainValidationError("API key must contain at least 6 non-whitespace characters.")
        manager.factory.credential_manager.set_secret(entry.metadata.credential_key, trimmed_key)
        cfg = dict(row.configuration or {})
        cfg.pop("last_error", None)
        cfg.pop("last_error_at", None)
        cfg.pop("installed_models", None)
        cfg.pop("user_disconnected", None)
        _bump_state_revision(cfg)
        row.configuration = cfg or None
        row.is_available = False
        row.connection_status = ProviderConnectionStatus.UNKNOWN.value
        row.connection_message = "API key saved securely. Run Connect or Test Connection to verify access."
    elif payload.clear_api_key:
        if not row.requires_api_key or not entry.metadata.credential_key:
            raise DomainValidationError(
                f"Provider '{row.provider_id}' does not store an API key."
            )
        manager.factory.credential_manager.delete_secret(entry.metadata.credential_key)
        record_provider_probe_state(
            row,
            success=False,
            status=ProviderConnectionStatus.UNCONFIGURED,
            message="API key removed. Save a Free Tier API key to re-enable.",
            now=now,
            clear_history=True,
            clear_user_disconnected=True,
        )
        cfg = dict(row.configuration or {})
        _bump_state_revision(cfg)
        row.configuration = cfg
        if manager.get_cloud_fallback_provider_id(db) == row.provider_id:
            settings_service.upsert_setting(
                db,
                AI_SETTING_CLOUD_FALLBACK_ENABLED,
                SettingPutRequest(value="false", value_type=SettingValueType.BOOLEAN),
            )
            settings_service.upsert_setting(
                db,
                AI_SETTING_CLOUD_FALLBACK_PROVIDER,
                SettingPutRequest(value=None, value_type=SettingValueType.STRING),
            )

    config = dict(row.configuration or {})
    if "configuration" in fields and payload.configuration is not None:
        safe_cfg = assert_safe_provider_configuration(payload.configuration) or {}
        if safe_cfg.get("base_url"):
            if row.provider_id == OLLAMA_PROVIDER_ID:
                safe_cfg["base_url"] = validate_ollama_base_url(str(safe_cfg["base_url"]))
            elif row.provider_id == GEMINI_PROVIDER_ID:
                safe_cfg["base_url"] = validate_gemini_base_url(str(safe_cfg["base_url"]))
            elif row.provider_id == GROQ_PROVIDER_ID:
                safe_cfg["base_url"] = validate_groq_base_url(str(safe_cfg["base_url"]))
            elif row.provider_id == OPENROUTER_PROVIDER_ID:
                safe_cfg["base_url"] = validate_openrouter_base_url(str(safe_cfg["base_url"]))
            else:
                safe_cfg["base_url"] = validate_http_base_url(str(safe_cfg["base_url"]))
        if "free_models_only" in safe_cfg:
            if row.provider_id != OPENROUTER_PROVIDER_ID:
                raise DomainValidationError(
                    f"Provider '{row.provider_id}' does not support a 'free_models_only' toggle."
                )
            raw_toggle = safe_cfg.pop("free_models_only")
            if not isinstance(raw_toggle, bool):
                raise DomainValidationError("'free_models_only' must be a boolean.")
            if not raw_toggle and not payload.confirm_allow_paid_models:
                raise DomainValidationError(
                    "Disabling OpenRouter Free Models Only mode requires explicit confirmation (confirm_allow_paid_models=true)."
                )
            config["free_models_only"] = raw_toggle
        config.update(safe_cfg)
        row.configuration = config

    if "base_url" in fields and payload.base_url is not None:
        if row.provider_id == OLLAMA_PROVIDER_ID:
            normalized_url = validate_ollama_base_url(payload.base_url)
        elif row.provider_id == GEMINI_PROVIDER_ID:
            normalized_url = validate_gemini_base_url(payload.base_url)
        elif row.provider_id == GROQ_PROVIDER_ID:
            normalized_url = validate_groq_base_url(payload.base_url)
        elif row.provider_id == OPENROUTER_PROVIDER_ID:
            normalized_url = validate_openrouter_base_url(payload.base_url)
        else:
            normalized_url = validate_http_base_url(payload.base_url)
        config["base_url"] = normalized_url
        _bump_state_revision(config)
        row.configuration = config
        row.is_available = False
        row.connection_status = ProviderConnectionStatus.UNKNOWN.value
        row.connection_message = "Endpoint URL updated. Run Test Connection to verify reachability."

    if "free_models_only" in fields and payload.free_models_only is not None:
        if row.provider_id != OPENROUTER_PROVIDER_ID:
            raise DomainValidationError(
                f"Provider '{row.provider_id}' does not support toggling 'free_models_only'."
            )
        if not payload.free_models_only and not payload.confirm_allow_paid_models:
            raise DomainValidationError(
                "Disabling OpenRouter Free Models Only mode requires explicit user confirmation (confirm_allow_paid_models=true)."
            )
        prev_free_only = bool(config.get("free_models_only", True))
        config["free_models_only"] = payload.free_models_only
        raw_catalog = config.get("openrouter_models_catalog")
        if isinstance(raw_catalog, dict) and raw_catalog:
            config["installed_models"] = [
                cid
                for cid, entry in raw_catalog.items()
                if isinstance(entry, dict)
                and bool(entry.get("is_available", True))
                and (
                    entry.get("pricing_status") == OPENROUTER_PRICING_STATUS_FREE
                    or (
                        not payload.free_models_only
                        and entry.get("pricing_status") != OPENROUTER_PRICING_STATUS_UNVERIFIED
                    )
                )
            ]
        row.configuration = config
        if prev_free_only != payload.free_models_only:
            _audit_manager.record(
                db,
                level=LogLevel.WARNING if not payload.free_models_only else LogLevel.INFO,
                event_type="ai.openrouter_free_mode_changed",
                message=(
                    "User explicitly allowed paid OpenRouter models after confirmation."
                    if not payload.free_models_only
                    else "Restored strict OpenRouter Free Models Only enforcement."
                ),
                metadata={
                    "provider_id": row.provider_id,
                    "free_models_only": payload.free_models_only,
                    "selected_model_preserved": row.selected_model,
                },
            )

    if "connect_timeout_seconds" in fields and payload.connect_timeout_seconds is not None:
        config["connect_timeout_seconds"] = payload.connect_timeout_seconds
        row.configuration = config

    if "timeout_seconds" in fields and payload.timeout_seconds is not None:
        config["timeout_seconds"] = payload.timeout_seconds
        row.configuration = config

    if "temperature" in fields and payload.temperature is not None:
        config["temperature"] = payload.temperature
        row.configuration = config

    if "max_tokens" in fields:
        if payload.max_tokens is None:
            config.pop("max_tokens", None)
        else:
            config["max_tokens"] = payload.max_tokens
        row.configuration = config or None

    if "stream_by_default" in fields and payload.stream_by_default is not None:
        config["stream_by_default"] = payload.stream_by_default
        row.configuration = config

    if "selected_model" in fields:
        if payload.selected_model is None or not payload.selected_model.strip():
            row.selected_model = None
        else:
            row.selected_model = _validate_provider_model_id(
                row.provider_id,
                payload.selected_model,
                configuration=dict(row.configuration or config),
            )
        if manager.get_selected_provider_id(db) == row.provider_id:
            settings_service.upsert_setting(
                db,
                AI_SETTING_SELECTED_MODEL,
                SettingPutRequest(
                    value=row.selected_model,
                    value_type=SettingValueType.STRING,
                    description="Selected model ID for active AI provider.",
                ),
            )

    if "is_enabled" in fields and payload.is_enabled is not None:
        row.is_enabled = payload.is_enabled
        cfg = dict(row.configuration or {})
        _bump_state_revision(cfg)
        if not row.is_enabled:
            row.is_available = False
        else:
            cfg.pop("user_disconnected", None)
        row.configuration = cfg

    row.updated_at = now
    db.commit()
    db.refresh(row)

    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="ai.provider_updated",
        message=f"Updated AI provider '{row.provider_id}'.",
        metadata={
            "provider_id": row.provider_id,
            "is_enabled": row.is_enabled,
            "selected_model": row.selected_model,
            "credential_updated": "api_key" in fields or payload.clear_api_key,
        },
    )

    if event_manager is not None:
        event_manager.publish_sync(
            EventType.AI_PROVIDER_STATUS_CHANGED,
            {
                "provider_id": row.provider_id,
                "is_enabled": row.is_enabled,
                "is_available": row.is_available,
                "connection_status": row.connection_status,
                "selected_model": row.selected_model,
            },
        )

    return to_provider_status_response(row, manager)


def disconnect_provider(
    db: Session,
    manager: AIProviderManager,
    provider_id: str,
    *,
    event_manager: EventManager | None = None,
) -> AIProviderStatusResponse:
    """Disconnect a provider cleanly and purge any stored cloud API key from the DPAPI vault."""
    row = manager.get_provider_row(db, provider_id)
    entry = manager.registry.get_entry(row.provider_id)
    now = utc_now()

    if row.requires_api_key and entry.metadata.credential_key:
        manager.factory.credential_manager.delete_secret(entry.metadata.credential_key)
        next_status = ProviderConnectionStatus.UNCONFIGURED
        next_message = "Disconnected and removed encrypted API key from vault."
    else:
        next_status = ProviderConnectionStatus.DISCONNECTED
        next_message = "Disconnected by user. Run Test Connection to reconnect."

    record_provider_probe_state(
        row,
        success=False,
        status=next_status,
        message=next_message,
        now=now,
        clear_history=True,
    )
    cfg = dict(row.configuration or {})
    cfg["user_disconnected"] = True
    _bump_state_revision(cfg)
    row.configuration = cfg

    if manager.get_cloud_fallback_provider_id(db) == row.provider_id:
        settings_service.upsert_setting(
            db,
            AI_SETTING_CLOUD_FALLBACK_ENABLED,
            SettingPutRequest(value="false", value_type=SettingValueType.BOOLEAN),
        )
        settings_service.upsert_setting(
            db,
            AI_SETTING_CLOUD_FALLBACK_PROVIDER,
            SettingPutRequest(value=None, value_type=SettingValueType.STRING),
        )

    db.commit()
    db.refresh(row)

    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="ai.provider_disconnected",
        message=f"Disconnected AI provider '{row.provider_id}'.",
        metadata={
            "provider_id": row.provider_id,
            "connection_status": row.connection_status,
            "credential_removed": bool(row.requires_api_key),
        },
    )

    if event_manager is not None:
        event_manager.publish_sync(
            EventType.AI_PROVIDER_STATUS_CHANGED,
            {
                "provider_id": row.provider_id,
                "is_enabled": row.is_enabled,
                "is_available": row.is_available,
                "connection_status": row.connection_status,
            },
        )

    return to_provider_status_response(row, manager)


def sync_provider_after_credential_change(
    db: Session,
    manager: AIProviderManager,
    credential_key: str,
    *,
    deleted: bool,
    event_manager: EventManager | None = None,
) -> None:
    """Keep AIProviderConfig synchronized whenever DPAPI vault entries are mutated directly."""
    normalized_key = credential_key.strip().lower()
    manager.sync_providers_to_db(db)
    for meta in manager.registry.list_metadata():
        if not meta.credential_key or meta.credential_key.strip().lower() != normalized_key:
            continue
        row = manager.get_provider_row(db, meta.provider_id)
        now = utc_now()
        if deleted:
            record_provider_probe_state(
                row,
                success=False,
                status=ProviderConnectionStatus.UNCONFIGURED,
                message="API key deleted via Credential Manager. Save a key to re-enable.",
                now=now,
                clear_history=True,
                clear_user_disconnected=True,
            )
            cfg = dict(row.configuration or {})
            _bump_state_revision(cfg)
            row.configuration = cfg
            if manager.get_cloud_fallback_provider_id(db) == row.provider_id:
                settings_service.upsert_setting(
                    db,
                    AI_SETTING_CLOUD_FALLBACK_ENABLED,
                    SettingPutRequest(value="false", value_type=SettingValueType.BOOLEAN),
                )
                settings_service.upsert_setting(
                    db,
                    AI_SETTING_CLOUD_FALLBACK_PROVIDER,
                    SettingPutRequest(value=None, value_type=SettingValueType.STRING),
                )
        else:
            cfg = dict(row.configuration or {})
            cfg.pop("last_error", None)
            cfg.pop("last_error_at", None)
            cfg.pop("installed_models", None)
            cfg.pop("user_disconnected", None)
            _bump_state_revision(cfg)
            row.configuration = cfg
            row.is_available = False
            row.connection_status = ProviderConnectionStatus.UNKNOWN.value
            row.connection_message = "Credential updated in DPAPI vault. Run Test Connection to verify."
            row.updated_at = now
        db.commit()
        db.refresh(row)
        _audit_manager.record(
            db,
            level=LogLevel.INFO,
            event_type="ai.provider_credential_synced",
            message=f"Synchronized provider '{row.provider_id}' after vault credential {'removal' if deleted else 'update'}.",
            metadata={"provider_id": row.provider_id, "deleted": deleted},
        )
        if event_manager is not None:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_STATUS_CHANGED,
                {
                    "provider_id": row.provider_id,
                    "is_enabled": row.is_enabled,
                    "is_available": row.is_available,
                    "connection_status": row.connection_status,
                },
            )


def get_configuration(
    db: Session,
    manager: AIProviderManager,
) -> AIConfigurationResponse:
    """Return active AI provider selection, defaults, and zero-cost policy enforcement."""
    manager.sync_providers_to_db(db)
    selected_provider_id = manager.get_selected_provider_id(db)
    active_row = manager.get_provider_row(db, selected_provider_id)
    selected_model = manager.get_selected_model_id(db, selected_provider_id)

    raw_timeout = manager._get_setting_value(
        db,
        AI_SETTING_TIMEOUT_SECONDS,
        str(manager.factory.settings.ai_request_timeout_seconds),
    )
    raw_temp = manager._get_setting_value(db, AI_SETTING_TEMPERATURE, "0.2")
    raw_stream = manager._get_setting_value(db, AI_SETTING_STREAM_BY_DEFAULT, "true")

    return AIConfigurationResponse(
        selected_provider_id=selected_provider_id,
        selected_model_id=selected_model,
        timeout_seconds=float(raw_timeout or manager.factory.settings.ai_request_timeout_seconds),
        temperature=float(raw_temp or "0.2"),
        stream_by_default=(raw_stream or "true").strip().lower() in {"true", "1", "yes"},
        allow_cloud_providers=manager.is_cloud_allowed(db),
        cloud_fallback_enabled=manager.is_cloud_fallback_enabled(db),
        cloud_fallback_provider_id=manager.get_cloud_fallback_provider_id(db),
        zero_cost_policy_enforced=True,
        allow_paid_fallback=False,
        active_provider=to_provider_status_response(active_row, manager),
    )


def update_configuration(
    db: Session,
    manager: AIProviderManager,
    payload: AIConfigurationUpdateRequest,
    *,
    event_manager: EventManager | None = None,
) -> AIConfigurationResponse:
    """Update active provider selection and safe defaults while enforcing zero-cost rules."""
    manager.sync_providers_to_db(db)
    fields = payload.model_fields_set

    if "allow_cloud_providers" in fields and payload.allow_cloud_providers is not None:
        settings_service.upsert_setting(
            db,
            AI_SETTING_ALLOW_CLOUD,
            SettingPutRequest(
                value="true" if payload.allow_cloud_providers else "false",
                value_type=SettingValueType.BOOLEAN,
                description="Allow optional free-tier cloud AI providers.",
            ),
        )

    target_provider_id = (
        payload.selected_provider_id
        if "selected_provider_id" in fields and payload.selected_provider_id is not None
        else manager.get_selected_provider_id(db)
    )
    target_row = manager.get_provider_row(db, target_provider_id)
    manager.ensure_row_selectable(db, target_row)

    if "selected_provider_id" in fields and payload.selected_provider_id is not None:
        settings_service.upsert_setting(
            db,
            AI_SETTING_SELECTED_PROVIDER,
            SettingPutRequest(
                value=target_row.provider_id,
                value_type=SettingValueType.STRING,
                description="Active AI provider identifier.",
            ),
        )

    if "selected_model_id" in fields:
        if payload.selected_model_id is None or not payload.selected_model_id.strip():
            target_row.selected_model = None
        else:
            target_row.selected_model = _validate_provider_model_id(
                target_row.provider_id,
                payload.selected_model_id,
                configuration=dict(target_row.configuration or {}),
            )
        target_row.updated_at = utc_now()
        db.commit()
        db.refresh(target_row)
        settings_service.upsert_setting(
            db,
            AI_SETTING_SELECTED_MODEL,
            SettingPutRequest(
                value=target_row.selected_model,
                value_type=SettingValueType.STRING,
                description="Selected model ID for active AI provider.",
            ),
        )
    elif "selected_provider_id" in fields:
        settings_service.upsert_setting(
            db,
            AI_SETTING_SELECTED_MODEL,
            SettingPutRequest(
                value=target_row.selected_model,
                value_type=SettingValueType.STRING,
                description="Selected model ID for active AI provider.",
            ),
        )

    if "timeout_seconds" in fields and payload.timeout_seconds is not None:
        settings_service.upsert_setting(
            db,
            AI_SETTING_TIMEOUT_SECONDS,
            SettingPutRequest(
                value=str(payload.timeout_seconds),
                value_type=SettingValueType.FLOAT,
            ),
        )

    if "temperature" in fields and payload.temperature is not None:
        settings_service.upsert_setting(
            db,
            AI_SETTING_TEMPERATURE,
            SettingPutRequest(
                value=str(payload.temperature),
                value_type=SettingValueType.FLOAT,
            ),
        )

    if "stream_by_default" in fields and payload.stream_by_default is not None:
        settings_service.upsert_setting(
            db,
            AI_SETTING_STREAM_BY_DEFAULT,
            SettingPutRequest(
                value="true" if payload.stream_by_default else "false",
                value_type=SettingValueType.BOOLEAN,
            ),
        )

    if "cloud_fallback_provider_id" in fields:
        if payload.cloud_fallback_provider_id is None:
            settings_service.upsert_setting(
                db,
                AI_SETTING_CLOUD_FALLBACK_PROVIDER,
                SettingPutRequest(value=None, value_type=SettingValueType.STRING),
            )
        else:
            fb_row = manager.get_provider_row(db, payload.cloud_fallback_provider_id)
            verify_persisted_row_free_eligible(fb_row)
            if fb_row.provider_type != ProviderType.CLOUD.value:
                raise DomainValidationError(
                    "Explicit cloud fallback target must be an eligible free cloud provider (gemini, groq, or openrouter)."
                )
            settings_service.upsert_setting(
                db,
                AI_SETTING_CLOUD_FALLBACK_PROVIDER,
                SettingPutRequest(value=fb_row.provider_id, value_type=SettingValueType.STRING),
            )

    if "cloud_fallback_enabled" in fields and payload.cloud_fallback_enabled is not None:
        if payload.cloud_fallback_enabled:
            if not manager.is_cloud_allowed(db):
                raise AIProviderError(
                    AIErrorCode.PROVIDER_DISABLED,
                    "Enable cloud AI providers before opting into explicit cloud fallback.",
                    provider_id=target_row.provider_id,
                )
            effective_fb_id = manager.get_cloud_fallback_provider_id(db)
            if not effective_fb_id:
                raise DomainValidationError(
                    "Select an eligible cloud_fallback_provider_id before enabling cloud fallback."
                )
            fb_row = manager.get_provider_row(db, effective_fb_id)
            manager.ensure_row_selectable(db, fb_row)
            if fb_row.requires_api_key and not manager.has_provider_credential(fb_row.provider_id):
                raise AIProviderError(
                    AIErrorCode.PROVIDER_NOT_CONFIGURED,
                    f"Configure an API key for '{fb_row.provider_id}' before enabling it as cloud fallback.",
                    provider_id=fb_row.provider_id,
                )
        settings_service.upsert_setting(
            db,
            AI_SETTING_CLOUD_FALLBACK_ENABLED,
            SettingPutRequest(
                value="true" if payload.cloud_fallback_enabled else "false",
                value_type=SettingValueType.BOOLEAN,
                description="Explicit user consent for local Ollama -> approved free cloud fallback.",
            ),
        )

    if "allow_cloud_providers" in fields and payload.allow_cloud_providers is False:
        settings_service.upsert_setting(
            db,
            AI_SETTING_CLOUD_FALLBACK_ENABLED,
            SettingPutRequest(value="false", value_type=SettingValueType.BOOLEAN),
        )

    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="ai.configuration_updated",
        message=f"Active AI provider set to '{target_row.provider_id}'.",
        metadata={
            "selected_provider_id": target_row.provider_id,
            "selected_model_id": target_row.selected_model,
        },
    )

    if event_manager is not None:
        event_manager.publish_sync(
            EventType.AI_PROVIDER_STATUS_CHANGED,
            {
                "provider_id": target_row.provider_id,
                "selected_model": target_row.selected_model,
                "active": True,
            },
        )

    return get_configuration(db, manager)
