"""Connection probing service recording truthful live AI provider connectivity."""

from sqlalchemy.orm import Session

from app.ai.models import AIConnectionTestResult
from app.ai.provider_manager import AIProviderManager
from app.ai.schemas import AIConnectionTestResponse
from app.ai.services.provider_status_service import (
    auto_select_available_model_if_needed,
    get_provider_state_revision,
    record_provider_probe_state,
)
from app.core.constants import LogLevel, ProviderConnectionStatus
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.security.audit_manager import AuditManager

_audit_manager = AuditManager()


async def test_provider_connection(
    db: Session,
    manager: AIProviderManager,
    provider_id: str,
    *,
    event_manager: EventManager | None = None,
) -> AIConnectionTestResponse:
    """Run a real connection probe and persist verified connection state cleanly."""
    pre_row = manager.get_provider_row(db, provider_id)
    start_revision = get_provider_state_revision(pre_row)
    result: AIConnectionTestResult = await manager.test_provider_connection(db, provider_id)
    row = manager.get_provider_row(db, provider_id)
    db.expire(row)
    db.refresh(row)

    # Guard against stale in-flight connection probes overwriting concurrent disconnect/key removal.
    if get_provider_state_revision(row) != start_revision:
        return AIConnectionTestResponse(
            provider_id=row.provider_id,
            success=False,
            status=ProviderConnectionStatus(row.connection_status),
            message=(
                f"Connection probe for '{row.provider_id}' was superseded by a concurrent "
                "disconnect or credential update."
            ),
            latency_ms=result.latency_ms,
            available_models_count=0,
            tested_at=result.tested_at,
            details={"superseded": True},
        )

    previous_status = row.connection_status
    raw_models = result.details.get("eligible_models") or result.details.get("installed_models") or []
    eligible_ids = [str(m) for m in raw_models if isinstance(m, str) and m.strip()]
    raw_ollama_installed = result.details.get("ollama_installed")
    ollama_installed = bool(raw_ollama_installed) if isinstance(raw_ollama_installed, bool) else None
    rl_kind = (
        str(result.details["rate_limit_kind"])
        if result.details.get("rate_limit_kind")
        else None
    )
    raw_ra = result.details.get("retry_after_seconds")
    retry_after = float(raw_ra) if isinstance(raw_ra, int | float) else None
    cooldown_until = (
        str(result.details["cooldown_until"])
        if result.details.get("cooldown_until")
        else None
    )
    rl_details = (
        dict(result.details["rate_limit_details"])
        if isinstance(result.details.get("rate_limit_details"), dict)
        else None
    )
    rl_state: str | None = None
    if result.success:
        rl_state = "ok"
    elif result.status == ProviderConnectionStatus.QUOTA_EXHAUSTED:
        rl_state = "quota_exhausted"
    elif rl_kind:
        rl_state = "cooldown" if cooldown_until else "rate_limited"

    raw_catalog = result.details.get("catalog_by_id")
    catalog_by_id = dict(raw_catalog) if isinstance(raw_catalog, dict) else None

    record_provider_probe_state(
        row,
        success=result.success,
        status=result.status,
        message=result.message,
        now=result.tested_at,
        clear_user_disconnected=result.success,
        installed_models=eligible_ids if result.success else ([] if result.available_models_count == 0 else None),
        ollama_installed=ollama_installed,
        rate_limit_state=rl_state,
        rate_limit_kind=rl_kind,
        retry_after_seconds=retry_after,
        cooldown_until=cooldown_until,
        rate_limit_details=rl_details,
        catalog_by_id=catalog_by_id if result.success else None,
        catalog_fetched_at=result.tested_at.isoformat() if (result.success and catalog_by_id is not None) else None,
    )
    if result.success:
        auto_select_available_model_if_needed(db, manager, row, eligible_ids)
    db.commit()
    db.refresh(row)

    _audit_manager.record(
        db,
        level=LogLevel.INFO if result.success else LogLevel.WARNING,
        event_type="ai.connection_tested",
        message=f"Connection test for '{row.provider_id}': {result.status.value}.",
        metadata={
            "provider_id": row.provider_id,
            "success": result.success,
            "status": result.status.value,
            "available_models_count": result.available_models_count,
            "latency_ms": result.latency_ms,
        },
    )

    if event_manager is not None:
        if result.status == ProviderConnectionStatus.QUOTA_EXHAUSTED:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_QUOTA_EXHAUSTED,
                {
                    "provider_id": row.provider_id,
                    "status": row.connection_status,
                    "message": result.message,
                },
            )
        elif not result.success:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_CONNECTION_FAILED,
                {
                    "provider_id": row.provider_id,
                    "status": row.connection_status,
                    "message": result.message,
                },
            )
        elif previous_status != row.connection_status or result.success:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_STATUS_CHANGED,
                {
                    "provider_id": row.provider_id,
                    "status": row.connection_status,
                    "is_available": row.is_available,
                    "available_models_count": result.available_models_count,
                },
            )
        if result.success:
            event_manager.publish_sync(
                EventType.AI_MODEL_AVAILABILITY_CHANGED,
                {
                    "provider_id": row.provider_id,
                    "available_models_count": result.available_models_count,
                },
            )

    return AIConnectionTestResponse(
        provider_id=result.provider_id,
        success=result.success,
        status=result.status,
        message=result.message,
        latency_ms=result.latency_ms,
        available_models_count=result.available_models_count,
        tested_at=result.tested_at,
        details=result.details,
    )


async def connect_provider(
    db: Session,
    manager: AIProviderManager,
    provider_id: str,
    *,
    event_manager: EventManager | None = None,
) -> AIConnectionTestResponse:
    """Enable a registered provider logically and verify real connectivity."""
    row = manager.get_provider_row(db, provider_id)
    cfg = dict(row.configuration or {})
    changed = False
    if not row.is_enabled:
        row.is_enabled = True
        changed = True
    if cfg.pop("user_disconnected", None) is not None:
        row.configuration = cfg or None
        changed = True
    if changed:
        db.commit()
        db.refresh(row)
    return await test_provider_connection(
        db,
        manager,
        row.provider_id,
        event_manager=event_manager,
    )
