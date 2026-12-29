"""Provider configuration, status reporting, and credential wiring service."""

from sqlalchemy.orm import Session

from app.ai.configuration import (
    AI_SETTING_ALLOW_CLOUD,
    AI_SETTING_SELECTED_MODEL,
    AI_SETTING_SELECTED_PROVIDER,
    AI_SETTING_STREAM_BY_DEFAULT,
    AI_SETTING_TEMPERATURE,
    AI_SETTING_TIMEOUT_SECONDS,
    GEMINI_PROVIDER_ID,
    OLLAMA_PROVIDER_ID,
    PROVIDER_SPEC_BY_ID,
    assert_safe_provider_configuration,
    is_gemini_model_free_tier_verified,
    is_ollama_local_model_tag,
    validate_http_base_url,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import QUALIFYING_FREE_PRICING_CATEGORIES
from app.ai.provider_factory import verify_persisted_row_free_eligible
from app.ai.provider_manager import AIProviderManager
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
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.models.ai_provider import AIProviderConfig
from app.schemas.settings import SettingPutRequest
from app.security.audit_manager import AuditManager
from app.services import settings_service
from app.utils.datetime_utils import utc_now

_audit_manager = AuditManager()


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
        is_available=row.is_available,
        is_enabled=row.is_enabled,
        has_api_key=manager.has_provider_credential(row.provider_id),
        connection_status=ProviderConnectionStatus(row.connection_status),
        connection_message=row.connection_message,
        selected_model=row.selected_model,
        configuration=row.configuration,
        free_tier_verified_at=row.free_tier_verified_at,
        free_tier_notes=row.free_tier_notes,
        documentation_url=spec.documentation_url if spec else None,
        last_tested_at=row.last_tested_at,
        is_free_eligible=is_free_eligible,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _validate_provider_model_id(provider_id: str, model_id: str) -> str:
    cleaned = model_id.strip()
    if not cleaned:
        raise DomainValidationError("Model identifier cannot be empty.")
    if provider_id == GEMINI_PROVIDER_ID and not is_gemini_model_free_tier_verified(cleaned):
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
        manager.factory.credential_manager.set_secret(entry.metadata.credential_key, payload.api_key.strip())
        row.is_available = False
        row.connection_status = ProviderConnectionStatus.UNKNOWN.value
        row.connection_message = "API key saved securely. Run Test Connection to verify access."
    elif payload.clear_api_key:
        if not row.requires_api_key or not entry.metadata.credential_key:
            raise DomainValidationError(
                f"Provider '{row.provider_id}' does not store an API key."
            )
        manager.factory.credential_manager.delete_secret(entry.metadata.credential_key)
        row.is_available = False
        row.connection_status = ProviderConnectionStatus.UNCONFIGURED.value
        row.connection_message = "API key removed. Save a Free Tier API key to re-enable."

    config = dict(row.configuration or {})
    if "configuration" in fields and payload.configuration is not None:
        safe_cfg = assert_safe_provider_configuration(payload.configuration) or {}
        if safe_cfg.get("base_url"):
            safe_cfg["base_url"] = validate_http_base_url(str(safe_cfg["base_url"]))
        config.update(safe_cfg)
        row.configuration = config

    if "base_url" in fields and payload.base_url is not None:
        normalized_url = validate_http_base_url(payload.base_url)
        config["base_url"] = normalized_url
        row.configuration = config
        row.is_available = False
        row.connection_status = ProviderConnectionStatus.UNKNOWN.value
        row.connection_message = "Endpoint URL updated. Run Test Connection to verify reachability."

    if "timeout_seconds" in fields and payload.timeout_seconds is not None:
        config["timeout_seconds"] = payload.timeout_seconds
        row.configuration = config

    if "selected_model" in fields:
        if payload.selected_model is None or not payload.selected_model.strip():
            row.selected_model = None
        else:
            row.selected_model = _validate_provider_model_id(row.provider_id, payload.selected_model)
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
        if not row.is_enabled:
            row.is_available = False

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
