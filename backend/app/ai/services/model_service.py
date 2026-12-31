"""Model discovery, hardware recommendation, and consent-gated local download service."""

from sqlalchemy.orm import Session

from app.ai.configuration import OLLAMA_PROVIDER_ID
from app.ai.exceptions import AIProviderError
from app.ai.provider_manager import AIProviderManager
from app.ai.providers.ollama.client import detect_hardware_and_recommendations
from app.ai.schemas import (
    AIModelInfoResponse,
    AIModelsListResponse,
    AIOllamaModelPullResponse,
    HardwareProfileResponse,
    ModelRecommendationResponse,
)
from app.ai.services.provider_status_service import (
    auto_select_available_model_if_needed,
    record_provider_probe_state,
)
from app.core.constants import AIErrorCode, LogLevel, ProviderConnectionStatus
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.security.audit_manager import AuditManager
from app.utils.datetime_utils import utc_now

_audit_manager = AuditManager()


async def discover_models(
    db: Session,
    manager: AIProviderManager,
    *,
    provider_id: str | None = None,
    event_manager: EventManager | None = None,
) -> AIModelsListResponse:
    """Discover models for a provider and attach Ollama hardware advice when applicable."""
    target_id = (provider_id or manager.get_selected_provider_id(db)).strip().lower()
    row = manager.get_provider_row(db, target_id)

    hardware_resp: HardwareProfileResponse | None = None
    recommendations_resp: list[ModelRecommendationResponse] = []
    if target_id == OLLAMA_PROVIDER_ID:
        disk_anchor = str(manager.factory.settings.resolved_storage_dir)
        profile, recs = detect_hardware_and_recommendations(disk_anchor)
        hardware_resp = HardwareProfileResponse(
            total_ram_gb=profile.total_ram_gb,
            available_ram_gb=profile.available_ram_gb,
            disk_free_gb=profile.disk_free_gb,
            cpu_cores_logical=profile.cpu_cores_logical,
            tier=profile.tier,
        )
        recommendations_resp = [
            ModelRecommendationResponse(
                model=rec.model,
                title=rec.title,
                min_ram_gb=rec.min_ram_gb,
                approximate_download_gb=rec.approximate_download_gb,
                rationale=rec.rationale,
                install_command=rec.install_command,
                recommended_for_host=rec.recommended_for_host,
            )
            for rec in recs
        ]

    try:
        discovered = await manager.list_provider_models(db, target_id)
    except AIProviderError as exc:
        now = utc_now()
        if exc.ai_error_code == AIErrorCode.PROVIDER_NOT_CONFIGURED:
            err_status = ProviderConnectionStatus.UNCONFIGURED
        elif exc.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED:
            err_status = ProviderConnectionStatus.QUOTA_EXHAUSTED
        elif exc.ai_error_code in {AIErrorCode.CONNECTION_FAILED, AIErrorCode.PROVIDER_UNAVAILABLE}:
            err_status = ProviderConnectionStatus.DISCONNECTED
        else:
            err_status = ProviderConnectionStatus.ERROR
        record_provider_probe_state(
            row,
            success=False,
            status=err_status,
            message=exc.message,
            now=now,
        )
        db.commit()
        raise

    now = utc_now()
    record_provider_probe_state(
        row,
        success=True,
        status=ProviderConnectionStatus.CONNECTED,
        message=f"Discovered {len(discovered)} available model(s).",
        now=now,
    )
    auto_select_available_model_if_needed(db, manager, row, [m.id for m in discovered])
    db.commit()

    if event_manager is not None:
        event_manager.publish_sync(
            EventType.AI_MODEL_AVAILABILITY_CHANGED,
            {
                "provider_id": row.provider_id,
                "available_models_count": len(discovered),
            },
        )

    return AIModelsListResponse(
        provider_id=row.provider_id,
        models=[
            AIModelInfoResponse(
                id=m.id,
                name=m.name,
                provider_id=m.provider_id,
                description=m.description,
                context_window=m.context_window,
                parameter_size=m.parameter_size,
                quantization=m.quantization,
                size_bytes=m.size_bytes,
                is_free_tier_verified=m.is_free_tier_verified,
                supports_streaming=m.supports_streaming,
                supports_structured_output=m.supports_structured_output,
                details=m.details,
            )
            for m in discovered
        ],
        selected_model=manager.get_selected_model_id(db, row.provider_id),
        hardware=hardware_resp,
        recommendations=recommendations_resp,
    )


async def pull_local_model(
    db: Session,
    manager: AIProviderManager,
    *,
    provider_id: str,
    model_id: str,
    confirm_download: bool,
    event_manager: EventManager | None = None,
) -> AIOllamaModelPullResponse:
    """Trigger an explicit user-confirmed local model download."""
    result = await manager.pull_model(
        db,
        provider_id,
        model_id,
        confirm_download=confirm_download,
    )
    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="ai.model_pulled",
        message=f"Pulled local model '{result.model}' for provider '{result.provider_id}'.",
        metadata={
            "provider_id": result.provider_id,
            "model": result.model,
            "completed": result.completed,
        },
    )
    if event_manager is not None and result.completed:
        event_manager.publish_sync(
            EventType.AI_MODEL_AVAILABILITY_CHANGED,
            {"provider_id": result.provider_id, "pulled_model": result.model},
        )
    return AIOllamaModelPullResponse(
        provider_id=result.provider_id,
        model=result.model,
        status=result.status,
        message=result.message,
        completed=result.completed,
    )
