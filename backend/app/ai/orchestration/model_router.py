"""Model routing layer bridging orchestration onto Phase 4 free-tier providers."""

from sqlalchemy.orm import Session

from app.ai.exceptions import AIProviderError
from app.ai.models import AIGenerationRequest, AIGenerationResult
from app.ai.orchestration.exceptions import map_provider_error
from app.ai.provider_manager import AIProviderManager
from app.ai.services.provider_status_service import (
    get_provider_state_revision,
    record_provider_failure_from_error,
    record_provider_success_metadata,
)
from app.events.event_manager import EventManager
from app.events.event_types import EventType


class ModelRouter:
    """Route structured and text orchestration calls through the Phase 4 AIProviderManager."""

    def __init__(
        self,
        provider_manager: AIProviderManager,
        *,
        event_manager: EventManager | None = None,
    ) -> None:
        self._provider_manager = provider_manager
        self._event_manager = event_manager

    def resolve_active_target(
        self,
        db: Session,
        *,
        provider_id: str | None = None,
        model_id: str | None = None,
    ) -> tuple[str, str | None]:
        """Resolve and validate the selected free provider/model without paid fallback."""
        try:
            provider, row = self._provider_manager.resolve_provider(
                db,
                provider_id,
                model_override=model_id,
                require_enabled=True,
            )
            effective_model = model_id or row.selected_model
            return provider.provider_id, effective_model
        except AIProviderError as exc:
            raise map_provider_error(exc) from exc

    async def _dispatch(
        self,
        db: Session,
        *,
        stage: str,
        system_prompt: str,
        user_prompt: str,
        provider_id: str | None,
        model_id: str | None,
        response_format: str,
        temperature: float = 0.1,
    ) -> AIGenerationResult:
        resolved_provider_id = (
            provider_id.strip().lower()
            if provider_id and provider_id.strip()
            else self._provider_manager.get_selected_provider_id(db)
        )
        effective_model = model_id
        provider_cfg: dict[str, object] = {}
        start_revision = 0
        if self._provider_manager.registry.has_provider(resolved_provider_id):
            row = self._provider_manager.get_provider_row(db, resolved_provider_id)
            provider_cfg = dict(row.configuration or {})
            start_revision = get_provider_state_revision(row)
            if effective_model is None:
                effective_model = self._provider_manager.get_selected_model_id(
                    db, resolved_provider_id
                )

        if self._event_manager is not None:
            self._event_manager.publish_sync(
                EventType.AI_PROVIDER_REQUEST_STARTED,
                {
                    "stage": stage,
                    "provider_id": resolved_provider_id,
                    "model_id": effective_model,
                    "response_format": response_format,
                },
            )

        raw_max_tokens = provider_cfg.get("max_tokens")
        effective_max_tokens: int | None = None
        if isinstance(raw_max_tokens, int) and raw_max_tokens > 0:
            effective_max_tokens = raw_max_tokens

        request = AIGenerationRequest(
            system_prompt=system_prompt,
            prompt=user_prompt,
            model=effective_model,
            temperature=temperature,
            max_tokens=effective_max_tokens,
            response_format="json" if response_format == "json" else "text",
            stream=False,
        )

        try:
            result = await self._provider_manager.generate(
                db,
                request,
                provider_id=provider_id,
                allow_cloud_fallback=(provider_id is None),
            )
        except AIProviderError as exc:
            failed_id = (exc.provider_id or resolved_provider_id).strip().lower()
            self._persist_failure_if_applicable(
                db,
                failed_id,
                exc,
                expected_revision=start_revision if failed_id == resolved_provider_id else None,
            )
            raise map_provider_error(exc) from exc

        if self._provider_manager.registry.has_provider(result.provider_id):
            success_row = self._provider_manager.get_provider_row(db, result.provider_id)
            db.expire(success_row)
            db.refresh(success_row)
            if (
                result.provider_id != resolved_provider_id
                or get_provider_state_revision(success_row) == start_revision
            ):
                record_provider_success_metadata(
                    db,
                    success_row,
                    result.raw_metadata,
                )

        if self._event_manager is not None:
            self._event_manager.publish_sync(
                EventType.AI_PROVIDER_REQUEST_COMPLETED,
                {
                    "stage": stage,
                    "provider_id": result.provider_id,
                    "model": result.model,
                    "latency_ms": result.latency_ms,
                },
            )
        return result

    def _persist_failure_if_applicable(
        self,
        db: Session,
        provider_id: str,
        exc: AIProviderError,
        *,
        expected_revision: int | None = None,
    ) -> None:
        if not self._provider_manager.registry.has_provider(provider_id):
            return
        row = self._provider_manager.get_provider_row(db, provider_id)
        db.expire(row)
        db.refresh(row)
        if expected_revision is not None and get_provider_state_revision(row) != expected_revision:
            return
        record_provider_failure_from_error(
            db,
            row,
            exc,
            event_manager=self._event_manager,
        )

    async def generate_structured_json(
        self,
        db: Session,
        *,
        stage: str,
        system_prompt: str,
        user_prompt: str,
        provider_id: str | None = None,
        model_id: str | None = None,
    ) -> AIGenerationResult:
        """Execute a JSON-formatted inference call through the active free provider."""
        return await self._dispatch(
            db,
            stage=stage,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            provider_id=provider_id,
            model_id=model_id,
            response_format="json",
            temperature=0.05,
        )

    async def generate_text(
        self,
        db: Session,
        *,
        stage: str,
        system_prompt: str,
        user_prompt: str,
        provider_id: str | None = None,
        model_id: str | None = None,
    ) -> AIGenerationResult:
        """Execute a conversational text response call through the active free provider."""
        return await self._dispatch(
            db,
            stage=stage,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            provider_id=provider_id,
            model_id=model_id,
            response_format="text",
            temperature=0.2,
        )
