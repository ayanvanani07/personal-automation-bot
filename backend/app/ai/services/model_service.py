"""Model discovery, hardware recommendation, download progress tracking, and consent-gated model management."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.configuration import (
    AI_SETTING_SELECTED_MODEL,
    OLLAMA_PROVIDER_ID,
    OPENROUTER_PROVIDER_ID,
    is_ollama_local_model_tag,
)
from app.ai.exceptions import AIProviderError
from app.ai.provider_manager import AIProviderManager
from app.ai.providers.ollama.client import detect_hardware_and_recommendations
from app.ai.schemas import (
    AIModelInfoResponse,
    AIModelsListResponse,
    AIOllamaModelDeleteResponse,
    AIOllamaModelPullResponse,
    AIOllamaPullJobResponse,
    HardwareProfileResponse,
    ModelRecommendationResponse,
)
from app.ai.services.provider_status_service import (
    auto_select_available_model_if_needed,
    get_provider_state_revision,
    record_provider_probe_state,
)
from app.core.constants import (
    AIErrorCode,
    LogLevel,
    ProviderConnectionStatus,
    SettingValueType,
)
from app.core.exceptions import ConflictError, NotFoundError
from app.database.session import get_session_factory
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.schemas.settings import SettingPutRequest
from app.security.audit_manager import AuditManager
from app.services import settings_service
from app.utils.datetime_utils import utc_now

_audit_manager = AuditManager()
_MAX_TRACKED_PULL_JOBS = 20


@dataclass
class _PullJobRecord:
    """Mutable runtime tracker for an asynchronous local model download."""

    pull_id: str
    provider_id: str
    model: str
    started_at: datetime
    updated_at: datetime
    status: Literal["starting", "pulling", "verifying", "completed", "cancelled", "failed"] = (
        "starting"
    )
    progress_message: str = "Starting download..."
    digest: str | None = None
    total_bytes: int | None = None
    completed_bytes: int | None = None
    percent: float = 0.0
    completed: bool = False
    cancelled: bool = False
    error: str | None = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None

    def to_response(self) -> AIOllamaPullJobResponse:
        return AIOllamaPullJobResponse(
            pull_id=self.pull_id,
            provider_id=self.provider_id,
            model=self.model,
            status=self.status,
            progress_message=self.progress_message,
            digest=self.digest,
            total_bytes=self.total_bytes,
            completed_bytes=self.completed_bytes,
            percent=self.percent,
            completed=self.completed,
            cancelled=self.cancelled,
            error=self.error,
            started_at=self.started_at,
            updated_at=self.updated_at,
        )


_pull_jobs: dict[str, _PullJobRecord] = {}


def _prune_old_pull_jobs() -> None:
    if len(_pull_jobs) <= _MAX_TRACKED_PULL_JOBS:
        return
    terminal = sorted(
        (job for job in _pull_jobs.values() if job.status in {"completed", "cancelled", "failed"}),
        key=lambda item: item.updated_at,
    )
    for item in terminal[: max(0, len(_pull_jobs) - _MAX_TRACKED_PULL_JOBS)]:
        _pull_jobs.pop(item.pull_id, None)


def _classify_pull_stage(
    status_text: str,
) -> Literal["starting", "pulling", "verifying", "completed"]:
    lowered = status_text.strip().lower()
    if lowered == "success":
        return "completed"
    if "verify" in lowered or "writing" in lowered:
        return "verifying"
    if "pulling" in lowered or "download" in lowered:
        return "pulling"
    return "pulling"


def _emit_pull_progress(event_manager: EventManager | None, job: _PullJobRecord) -> None:
    if event_manager is None:
        return
    event_manager.publish_sync(
        EventType.AI_MODEL_PULL_PROGRESS,
        {
            "pull_id": job.pull_id,
            "provider_id": job.provider_id,
            "model": job.model,
            "status": job.status,
            "progress_message": job.progress_message,
            "percent": job.percent,
            "completed_bytes": job.completed_bytes,
            "total_bytes": job.total_bytes,
            "completed": job.completed,
            "cancelled": job.cancelled,
            "error": job.error,
        },
    )


async def discover_models(
    db: Session,
    manager: AIProviderManager,
    *,
    provider_id: str | None = None,
    include_all: bool = False,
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

    start_revision = get_provider_state_revision(row)
    free_models_only: bool | None = None
    total_discovered_count: int | None = None
    excluded_models_count: int | None = None
    catalog_by_id: dict[str, dict[str, object]] | None = None
    catalog_fetched_at: str | None = None

    try:
        if target_id == OPENROUTER_PROVIDER_ID:
            provider, row = manager.resolve_provider(db, target_id, require_enabled=True)
            if hasattr(provider, "list_catalog"):
                selectable, all_models, stats = await provider.list_catalog()  # type: ignore[attr-defined]
                discovered_ids = [m.id for m in selectable]
                returned_models = all_models if include_all else selectable
                free_models_only = bool((row.configuration or {}).get("free_models_only", True))
                total_discovered_count = int(stats.get("total_count", len(all_models)))
                excluded_models_count = max(0, len(all_models) - len(selectable))
                catalog_by_id = provider.export_catalog_cache()  # type: ignore[attr-defined]
                catalog_fetched_at = utc_now().isoformat()
            else:
                selectable = await manager.list_provider_models(db, target_id)
                discovered_ids = [m.id for m in selectable]
                returned_models = selectable
        else:
            selectable = await manager.list_provider_models(db, target_id)
            discovered_ids = [m.id for m in selectable]
            returned_models = selectable
    except AIProviderError as exc:
        db.expire(row)
        db.refresh(row)
        if get_provider_state_revision(row) != start_revision:
            raise
        now = utc_now()
        if exc.ai_error_code == AIErrorCode.PROVIDER_NOT_CONFIGURED:
            err_status = ProviderConnectionStatus.UNCONFIGURED
        elif exc.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED:
            err_status = ProviderConnectionStatus.QUOTA_EXHAUSTED
        elif exc.ai_error_code in {AIErrorCode.CONNECTION_FAILED, AIErrorCode.PROVIDER_UNAVAILABLE}:
            err_status = ProviderConnectionStatus.DISCONNECTED
        else:
            err_status = ProviderConnectionStatus.ERROR
        err_details = exc.details if isinstance(exc.details, dict) else {}
        record_provider_probe_state(
            row,
            success=False,
            status=err_status,
            message=exc.message,
            now=now,
            rate_limit_kind=str(err_details["rate_limit_kind"]) if err_details.get("rate_limit_kind") else None,
            retry_after_seconds=float(err_details["retry_after_seconds"]) if isinstance(err_details.get("retry_after_seconds"), int | float) else None,
            cooldown_until=str(err_details["cooldown_until"]) if err_details.get("cooldown_until") else None,
            rate_limit_details=dict(err_details["rate_limit_details"]) if isinstance(err_details.get("rate_limit_details"), dict) else None,
        )
        db.commit()
        raise

    db.expire(row)
    db.refresh(row)
    if get_provider_state_revision(row) == start_revision:
        now = utc_now()
        record_provider_probe_state(
            row,
            success=True,
            status=ProviderConnectionStatus.CONNECTED,
            message=f"Discovered {len(discovered_ids)} selectable model(s).",
            now=now,
            clear_user_disconnected=True,
            installed_models=discovered_ids,
            ollama_installed=True if target_id == OLLAMA_PROVIDER_ID else None,
            catalog_by_id=catalog_by_id,
            catalog_fetched_at=catalog_fetched_at,
        )
        auto_select_available_model_if_needed(db, manager, row, discovered_ids)
        db.commit()

        if event_manager is not None:
            event_manager.publish_sync(
                EventType.AI_MODEL_AVAILABILITY_CHANGED,
                {
                    "provider_id": row.provider_id,
                    "available_models_count": len(discovered_ids),
                },
            )

    selected_model = manager.get_selected_model_id(db, row.provider_id)
    selected_available = (selected_model in discovered_ids) if selected_model else None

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
                pricing_status=(
                    str(m.details["pricing_status"])
                    if isinstance(m.details, dict) and m.details.get("pricing_status")
                    else None
                ),
                is_available=(
                    bool(m.details.get("is_available", True))
                    if isinstance(m.details, dict)
                    else True
                ),
                is_selectable=(
                    bool(m.details.get("is_selectable", True))
                    if isinstance(m.details, dict)
                    else True
                ),
                details=m.details,
            )
            for m in returned_models
        ],
        selected_model=selected_model,
        selected_model_available=selected_available,
        free_models_only=free_models_only,
        total_discovered_count=total_discovered_count,
        excluded_models_count=excluded_models_count,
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


async def start_pull_job(
    db: Session,
    manager: AIProviderManager,
    *,
    provider_id: str,
    model_id: str,
    confirm_download: bool,
    event_manager: EventManager | None = None,
) -> AIOllamaPullJobResponse:
    """Validate and start a tracked streaming Ollama model download with progress and cancel support."""
    normalized_provider = provider_id.strip().lower()
    if normalized_provider != OLLAMA_PROVIDER_ID:
        raise AIProviderError(
            AIErrorCode.UNSUPPORTED_CAPABILITY,
            f"Streaming tracked downloads are only supported for '{OLLAMA_PROVIDER_ID}'.",
            provider_id=normalized_provider,
            model_id=model_id,
        )

    normalized_model = model_id.strip()
    if not normalized_model:
        raise AIProviderError(
            AIErrorCode.MODEL_NOT_AVAILABLE,
            "Model identifier cannot be empty.",
            provider_id=OLLAMA_PROVIDER_ID,
        )
    if not confirm_download:
        raise AIProviderError(
            AIErrorCode.UNSUPPORTED_CAPABILITY,
            "Downloading a local Ollama model requires explicit user confirmation (confirm_download=true).",
            provider_id=OLLAMA_PROVIDER_ID,
            model_id=normalized_model,
        )
    if not is_ollama_local_model_tag(normalized_model):
        raise AIProviderError(
            AIErrorCode.PAID_PROVIDER_BLOCKED,
            f"Ollama cloud model '{normalized_model}' is blocked; only local Ollama models can be downloaded.",
            provider_id=OLLAMA_PROVIDER_ID,
            model_id=normalized_model,
        )

    # Validate provider enablement/policy up-front and capture concrete adapter instance.
    provider, _ = manager.resolve_provider(db, OLLAMA_PROVIDER_ID, require_enabled=True)

    for existing in _pull_jobs.values():
        if existing.model == normalized_model and existing.status in {"starting", "pulling", "verifying"}:
            raise ConflictError(
                f"Download for local model '{normalized_model}' is already in progress.",
                details={"pull_id": existing.pull_id, "model": normalized_model},
            )

    now = utc_now()
    pull_id = uuid.uuid4().hex
    job = _PullJobRecord(
        pull_id=pull_id,
        provider_id=OLLAMA_PROVIDER_ID,
        model=normalized_model,
        started_at=now,
        updated_at=now,
        progress_message=f"Starting download for '{normalized_model}'...",
    )
    _pull_jobs[pull_id] = job
    _prune_old_pull_jobs()

    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="ai.model_pull_started",
        message=f"Started tracked download for Ollama model '{normalized_model}'.",
        metadata={"pull_id": pull_id, "provider_id": OLLAMA_PROVIDER_ID, "model": normalized_model},
    )
    _emit_pull_progress(event_manager, job)

    async def _runner() -> None:
        last_emitted_percent = -10.0
        try:
            async for frame in provider.pull_model_stream(  # type: ignore[call-arg]
                normalized_model,
                confirm_download=True,
                cancel_event=job.cancel_event,
            ):
                job.updated_at = utc_now()
                if frame.cancelled:
                    job.status = "cancelled"
                    job.cancelled = True
                    job.completed = False
                    job.progress_message = f"Download of '{normalized_model}' cancelled by user."
                    _emit_pull_progress(event_manager, job)
                    return

                job.digest = frame.digest or job.digest
                if frame.total_bytes is not None:
                    job.total_bytes = frame.total_bytes
                if frame.completed_bytes is not None:
                    job.completed_bytes = frame.completed_bytes
                job.percent = frame.percent
                job.status = _classify_pull_stage(frame.status)
                job.progress_message = frame.status
                if frame.done:
                    job.status = "completed"
                    job.completed = True
                    job.percent = 100.0
                    job.progress_message = f"Model '{normalized_model}' downloaded successfully."

                if job.completed or abs(job.percent - last_emitted_percent) >= 5.0:
                    last_emitted_percent = job.percent
                    _emit_pull_progress(event_manager, job)

            if job.completed:
                session = get_session_factory()()
                try:
                    _audit_manager.record(
                        session,
                        level=LogLevel.INFO,
                        event_type="ai.model_pulled",
                        message=f"Pulled local model '{normalized_model}' for provider 'ollama'.",
                        metadata={
                            "pull_id": pull_id,
                            "provider_id": OLLAMA_PROVIDER_ID,
                            "model": normalized_model,
                            "completed": True,
                        },
                    )
                    try:
                        await discover_models(
                            session,
                            manager,
                            provider_id=OLLAMA_PROVIDER_ID,
                            event_manager=event_manager,
                        )
                    except (AIProviderError, SQLAlchemyError, RuntimeError):
                        if event_manager is not None:
                            event_manager.publish_sync(
                                EventType.AI_MODEL_AVAILABILITY_CHANGED,
                                {"provider_id": OLLAMA_PROVIDER_ID, "pulled_model": normalized_model},
                            )
                finally:
                    session.close()
        except asyncio.CancelledError:
            job.status = "cancelled"
            job.cancelled = True
            job.completed = False
            job.updated_at = utc_now()
            job.progress_message = f"Download of '{normalized_model}' cancelled by user."
            _emit_pull_progress(event_manager, job)
        except AIProviderError as exc:
            job.status = "failed"
            job.completed = False
            job.error = exc.message
            job.progress_message = exc.message
            job.updated_at = utc_now()
            _emit_pull_progress(event_manager, job)
        except (OSError, RuntimeError, ValueError, SQLAlchemyError) as exc:
            job.status = "failed"
            job.completed = False
            job.error = f"Unexpected failure downloading '{normalized_model}': {type(exc).__name__}"
            job.progress_message = job.error
            job.updated_at = utc_now()
            _emit_pull_progress(event_manager, job)

    job.task = asyncio.create_task(_runner())
    return job.to_response()


def get_pull_job(pull_id: str) -> AIOllamaPullJobResponse:
    """Return status and download progress for an Ollama model pull job."""
    job = _pull_jobs.get(pull_id)
    if job is None:
        raise NotFoundError("Ollama download job", pull_id)
    return job.to_response()


def list_pull_jobs() -> list[AIOllamaPullJobResponse]:
    """List active and recent Ollama model download jobs ordered newest-first."""
    ordered = sorted(_pull_jobs.values(), key=lambda item: item.started_at, reverse=True)
    return [job.to_response() for job in ordered]


async def cancel_pull_job(
    db: Session,
    *,
    pull_id: str,
    event_manager: EventManager | None = None,
) -> AIOllamaPullJobResponse:
    """Cancel an active Ollama model download safely without terminating the Ollama daemon."""
    job = _pull_jobs.get(pull_id)
    if job is None:
        raise NotFoundError("Ollama download job", pull_id)

    if job.status in {"completed", "failed", "cancelled"}:
        return job.to_response()

    job.cancel_event.set()
    if job.task is not None and not job.task.done():
        try:
            await asyncio.wait_for(asyncio.shield(job.task), timeout=1.0)
        except (TimeoutError, asyncio.CancelledError):
            job.task.cancel()
            try:
                await job.task
            except asyncio.CancelledError:
                job.status = "cancelled"

    if job.status != "cancelled":
        job.status = "cancelled"
        job.cancelled = True
        job.completed = False
        job.updated_at = utc_now()
        job.progress_message = f"Download of '{job.model}' cancelled by user."
        _emit_pull_progress(event_manager, job)

    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="ai.model_pull_cancelled",
        message=f"Cancelled download for Ollama model '{job.model}'.",
        metadata={"pull_id": job.pull_id, "model": job.model},
    )
    return job.to_response()


async def delete_local_model(
    db: Session,
    manager: AIProviderManager,
    *,
    provider_id: str,
    model_id: str,
    confirm_delete: bool,
    event_manager: EventManager | None = None,
) -> AIOllamaModelDeleteResponse:
    """Delete an installed local model only after explicit confirmation."""
    result = await manager.delete_model(
        db,
        provider_id,
        model_id,
        confirm_delete=confirm_delete,
    )
    row = manager.get_provider_row(db, provider_id)
    now = utc_now()
    cfg = dict(row.configuration or {})
    if isinstance(cfg.get("installed_models"), list):
        cfg["installed_models"] = [
            m for m in cfg["installed_models"] if isinstance(m, str) and m != result.model
        ]
        row.configuration = cfg
    if row.selected_model == result.model:
        row.selected_model = None
        if manager.get_selected_provider_id(db) == row.provider_id:
            settings_service.upsert_setting(
                db,
                AI_SETTING_SELECTED_MODEL,
                SettingPutRequest(
                    value=None,
                    value_type=SettingValueType.STRING,
                    description="Selected model ID for active AI provider.",
                ),
            )
    row.updated_at = now
    db.commit()

    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="ai.model_deleted",
        message=f"Deleted local model '{result.model}' for provider '{result.provider_id}'.",
        metadata={"provider_id": result.provider_id, "model": result.model},
    )
    if event_manager is not None:
        event_manager.publish_sync(
            EventType.AI_MODEL_AVAILABILITY_CHANGED,
            {"provider_id": result.provider_id, "deleted_model": result.model},
        )
    return AIOllamaModelDeleteResponse(
        provider_id=result.provider_id,
        model=result.model,
        deleted=result.deleted,
        message=result.message,
    )
