"""Application-level AI service layer coordinating inference, auditing, and events."""

import logging
from collections.abc import AsyncIterator

from sqlalchemy.orm import Session

from app.ai.configuration import (
    AI_SETTING_TEMPERATURE,
    AI_SETTING_TIMEOUT_SECONDS,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import (
    AIChatMessage,
    AIGenerationRequest,
    AIGenerationResult,
    AIStreamChunk,
)
from app.ai.provider_manager import AIProviderManager
from app.ai.schemas import AIGenerateRequest, AIGenerateResponse, AIUsageResponse
from app.ai.services.provider_status_service import record_provider_probe_state
from app.core.constants import AIErrorCode, LogLevel, ProviderConnectionStatus
from app.core.exceptions import DomainValidationError
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.security.audit_manager import AuditManager
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)
_audit_manager = AuditManager()


def _parse_float_setting(raw: str | None, fallback: float) -> float:
    if raw is None:
        return fallback
    try:
        return float(raw)
    except ValueError:
        return fallback


def _parse_optional_int(raw: object) -> int | None:
    if raw is None:
        return None
    try:
        parsed = int(raw)  # type: ignore[arg-type]
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _build_domain_request(
    db: Session,
    manager: AIProviderManager,
    payload: AIGenerateRequest,
    *,
    stream: bool,
) -> AIGenerationRequest:
    has_prompt = bool(payload.prompt and payload.prompt.strip())
    if not has_prompt and not payload.messages:
        raise DomainValidationError("Provide either 'prompt' or at least one entry in 'messages'.")

    target_id = (payload.provider_id or manager.get_selected_provider_id(db)).strip().lower()
    row_cfg: dict[str, object] = {}
    if manager.registry.has_provider(target_id):
        row = manager.get_provider_row(db, target_id)
        row_cfg = dict(row.configuration or {})

    global_timeout = _parse_float_setting(
        manager._get_setting_value(db, AI_SETTING_TIMEOUT_SECONDS),
        manager.factory.settings.ai_request_timeout_seconds,
    )
    provider_timeout = _parse_float_setting(
        str(row_cfg["timeout_seconds"]) if row_cfg.get("timeout_seconds") is not None else None,
        global_timeout,
    )
    global_temp = _parse_float_setting(
        manager._get_setting_value(db, AI_SETTING_TEMPERATURE),
        0.2,
    )
    provider_temp = _parse_float_setting(
        str(row_cfg["temperature"]) if row_cfg.get("temperature") is not None else None,
        global_temp,
    )
    provider_max_tokens = _parse_optional_int(row_cfg.get("max_tokens"))

    return AIGenerationRequest(
        prompt=payload.prompt,
        system_prompt=payload.system_prompt,
        messages=tuple(
            AIChatMessage(role=turn.role, content=turn.content) for turn in payload.messages
        ),
        model=payload.model_id,
        temperature=payload.temperature if payload.temperature is not None else provider_temp,
        max_tokens=payload.max_tokens if payload.max_tokens is not None else provider_max_tokens,
        timeout_seconds=(
            payload.timeout_seconds if payload.timeout_seconds is not None else provider_timeout
        ),
        response_format=payload.response_format,
        json_schema=payload.json_schema,
        stream=stream,
    )


def _handle_provider_failure(
    db: Session,
    manager: AIProviderManager,
    exc: AIProviderError,
    *,
    provider_id: str,
    event_manager: EventManager | None,
) -> None:
    row = manager.get_provider_row(db, provider_id)
    now = utc_now()

    if exc.ai_error_code == AIErrorCode.FREE_QUOTA_EXHAUSTED:
        record_provider_probe_state(
            row,
            success=False,
            status=ProviderConnectionStatus.QUOTA_EXHAUSTED,
            message=exc.message,
            now=now,
        )
        db.commit()
        if event_manager is not None:
            event_manager.publish_sync(
                EventType.AI_PROVIDER_QUOTA_EXHAUSTED,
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
    elif exc.ai_error_code == AIErrorCode.AUTHENTICATION_FAILED:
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
    else:
        cfg = dict(row.configuration or {})
        cfg["last_error"] = exc.message
        cfg["last_error_at"] = now.isoformat()
        row.configuration = cfg
        row.connection_message = exc.message
        row.last_tested_at = now
        row.updated_at = now
        db.commit()

    _audit_manager.record(
        db,
        level=LogLevel.WARNING,
        event_type="ai.generation_failed",
        message=f"AI generation failed on provider '{row.provider_id}' ({exc.ai_error_code.value}).",
        metadata={
            "provider_id": row.provider_id,
            "model_id": exc.model_id,
            "error_code": exc.ai_error_code.value,
        },
    )


async def generate_response(
    db: Session,
    manager: AIProviderManager,
    payload: AIGenerateRequest,
    *,
    event_manager: EventManager | None = None,
) -> AIGenerateResponse:
    """Execute a non-streaming inference call strictly through the selected free provider."""
    domain_req = _build_domain_request(db, manager, payload, stream=False)
    target_provider_id = (
        payload.provider_id or manager.get_selected_provider_id(db)
    ).strip().lower()

    try:
        result: AIGenerationResult = await manager.generate(
            db,
            domain_req,
            provider_id=payload.provider_id,
            allow_cloud_fallback=(payload.provider_id is None),
        )
    except AIProviderError as exc:
        failed_id = (exc.provider_id or target_provider_id).strip().lower()
        if manager.registry.has_provider(failed_id):
            _handle_provider_failure(
                db,
                manager,
                exc,
                provider_id=failed_id,
                event_manager=event_manager,
            )
        raise

    _audit_manager.record(
        db,
        level=LogLevel.INFO,
        event_type="ai.generated",
        message=f"Generated AI test response using '{result.provider_id}' ({result.model}).",
        metadata={
            "provider_id": result.provider_id,
            "model": result.model,
            "response_format": payload.response_format,
            "latency_ms": result.latency_ms,
            "total_tokens": result.usage.total_tokens,
        },
    )

    return AIGenerateResponse(
        provider_id=result.provider_id,
        model=result.model,
        content=result.content,
        structured_output=result.structured_output,
        finish_reason=result.finish_reason,
        usage=AIUsageResponse(
            prompt_tokens=result.usage.prompt_tokens,
            completion_tokens=result.usage.completion_tokens,
            total_tokens=result.usage.total_tokens,
        ),
        latency_ms=result.latency_ms,
        raw_metadata=result.raw_metadata,
    )


async def prepare_and_stream_response(
    db: Session,
    manager: AIProviderManager,
    payload: AIGenerateRequest,
    *,
    event_manager: EventManager | None = None,
) -> AsyncIterator[AIStreamChunk]:
    """Validate target provider up-front and yield normalized AIStreamChunk frames."""
    domain_req = _build_domain_request(db, manager, payload, stream=True)
    target_provider_id = (
        payload.provider_id or manager.get_selected_provider_id(db)
    ).strip().lower()

    # Validate eligibility, enablement, API key presence, and paid-model gates before HTTP stream opens.
    provider, row = manager.resolve_provider(
        db,
        target_provider_id,
        model_override=domain_req.model,
        timeout_override=domain_req.timeout_seconds,
        require_enabled=True,
    )
    if not provider.metadata.supports_streaming:
        raise AIProviderError(
            AIErrorCode.UNSUPPORTED_CAPABILITY,
            f"Provider '{row.provider_id}' does not support streaming responses.",
            provider_id=row.provider_id,
        )

    async def _iterator() -> AsyncIterator[AIStreamChunk]:
        try:
            async for chunk in manager.generate_stream(
                db,
                domain_req,
                provider_id=payload.provider_id,
                allow_cloud_fallback=(payload.provider_id is None),
            ):
                yield chunk
        except AIProviderError as exc:
            failed_id = (exc.provider_id or row.provider_id).strip().lower()
            _handle_provider_failure(
                db,
                manager,
                exc,
                provider_id=failed_id if manager.registry.has_provider(failed_id) else row.provider_id,
                event_manager=event_manager,
            )
            raise

    return _iterator()
