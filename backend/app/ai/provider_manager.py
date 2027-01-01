"""Central AIProviderManager coordinating active providers, models, and zero-cost enforcement."""

from collections.abc import AsyncIterator
from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.configuration import (
    AI_SETTING_ALLOW_CLOUD,
    AI_SETTING_CLOUD_FALLBACK_ENABLED,
    AI_SETTING_CLOUD_FALLBACK_PROVIDER,
    AI_SETTING_SELECTED_MODEL,
    AI_SETTING_SELECTED_PROVIDER,
    GEMINI_PROVIDER_ID,
    GROQ_PROVIDER_ID,
    OLLAMA_PROVIDER_ID,
    OPENROUTER_PROVIDER_ID,
)
from app.ai.exceptions import AIProviderError
from app.ai.models import (
    AIConnectionTestResult,
    AIGenerationRequest,
    AIGenerationResult,
    AIModelDeleteResult,
    AIModelInfo,
    AIModelPullProgress,
    AIModelPullResult,
    AIStreamChunk,
)
from app.ai.provider_factory import (
    AIProviderFactory,
    verify_persisted_row_free_eligible,
)
from app.ai.provider_registry import AIProviderRegistry, is_metadata_free_eligible
from app.core.constants import (
    AIErrorCode,
    LogLevel,
    ProviderConnectionStatus,
    ProviderType,
)
from app.models.ai_provider import AIProviderConfig
from app.models.app_setting import AppSetting
from app.security.audit_manager import AuditManager
from app.utils.datetime_utils import utc_now

_audit_manager = AuditManager()
_PROVIDER_DISPLAY_ORDER: dict[str, int] = {
    OLLAMA_PROVIDER_ID: 0,
    GEMINI_PROVIDER_ID: 1,
    GROQ_PROVIDER_ID: 2,
    OPENROUTER_PROVIDER_ID: 3,
}
_FALLBACK_TRIGGER_CODES: frozenset[AIErrorCode] = frozenset(
    {
        AIErrorCode.CONNECTION_FAILED,
        AIErrorCode.PROVIDER_UNAVAILABLE,
        AIErrorCode.REQUEST_TIMEOUT,
    }
)


class AIProviderManager:
    """Manage active AI provider selection, zero-cost policy, and error-safe execution."""

    def __init__(
        self,
        *,
        registry: AIProviderRegistry,
        factory: AIProviderFactory,
    ) -> None:
        self.registry = registry
        self.factory = factory

    def sync_providers_to_db(self, db: Session) -> list[AIProviderConfig]:
        """Ensure built-in providers and default selection exist in SQLite cleanly."""
        existing = {
            row.provider_id: row
            for row in db.scalars(select(AIProviderConfig)).all()
        }
        now = utc_now()
        synced: list[AIProviderConfig] = []

        for meta in self.registry.list_metadata():
            row = existing.get(meta.provider_id)
            if row is None:
                default_config = (
                    {"base_url": self.factory.settings.ai_ollama_base_url}
                    if meta.provider_id == OLLAMA_PROVIDER_ID
                    else None
                )
                initial_status = (
                    ProviderConnectionStatus.UNCONFIGURED.value
                    if meta.requires_api_key
                    else ProviderConnectionStatus.UNKNOWN.value
                )
                row = AIProviderConfig(
                    provider_id=meta.provider_id,
                    provider_name=meta.provider_name,
                    provider_type=meta.provider_type.value,
                    pricing_category=meta.pricing_category.value,
                    requires_api_key=meta.requires_api_key,
                    requires_payment_method=meta.requires_payment_method,
                    requires_billing_account=meta.requires_billing_account,
                    supports_streaming=meta.supports_streaming,
                    supports_structured_output=meta.supports_structured_output,
                    is_enabled=meta.is_enabled,
                    is_available=False,
                    connection_status=initial_status,
                    connection_message=(
                        "API key required before testing connection."
                        if meta.requires_api_key
                        else "Connection has not been tested yet."
                    ),
                    configuration=default_config,
                    free_tier_verified_at=meta.free_tier_verified_at,
                    free_tier_notes=meta.free_tier_notes,
                )
                db.add(row)
            else:
                # Refresh static capability & free-tier verification metadata without wiping user choices.
                row.provider_name = meta.provider_name
                row.provider_type = meta.provider_type.value
                row.supports_streaming = meta.supports_streaming
                row.supports_structured_output = meta.supports_structured_output
                row.free_tier_verified_at = meta.free_tier_verified_at
                row.free_tier_notes = meta.free_tier_notes
                row.updated_at = now
            synced.append(row)

        db.commit()
        for row in synced:
            db.refresh(row)
        return synced

    def _get_setting_value(self, db: Session, key: str, fallback: str | None = None) -> str | None:
        row = db.scalar(select(AppSetting).where(AppSetting.key == key))
        return row.value if row is not None else fallback

    def get_provider_row(self, db: Session, provider_id: str) -> AIProviderConfig:
        normalized = provider_id.strip().lower()
        row = db.scalar(
            select(AIProviderConfig).where(AIProviderConfig.provider_id == normalized)
        )
        if row is None:
            self.sync_providers_to_db(db)
            row = db.scalar(
                select(AIProviderConfig).where(AIProviderConfig.provider_id == normalized)
            )
        if row is None:
            raise AIProviderError(
                AIErrorCode.PROVIDER_NOT_FOUND,
                f"AI provider '{provider_id}' was not found.",
                provider_id=normalized,
            )
        return row

    def list_provider_rows(self, db: Session) -> list[AIProviderConfig]:
        rows = list(
            db.scalars(
                select(AIProviderConfig).order_by(AIProviderConfig.provider_id.asc())
            ).all()
        )
        existing_ids = {row.provider_id for row in rows}
        registered_ids = {meta.provider_id for meta in self.registry.list_metadata()}
        if not rows or not registered_ids.issubset(existing_ids):
            rows = self.sync_providers_to_db(db)
        return sorted(
            rows,
            key=lambda item: (_PROVIDER_DISPLAY_ORDER.get(item.provider_id, 99), item.provider_id),
        )

    def has_provider_credential(self, provider_id: str) -> bool:
        entry = self.registry.get_entry(provider_id)
        if not entry.metadata.requires_api_key or not entry.metadata.credential_key:
            return False
        secret = self.factory.credential_manager.get_secret(entry.metadata.credential_key)
        return bool(secret and secret.strip())

    def get_selected_provider_id(self, db: Session) -> str:
        raw = self._get_setting_value(
            db,
            AI_SETTING_SELECTED_PROVIDER,
            self.factory.settings.ai_default_provider,
        )
        return (raw or OLLAMA_PROVIDER_ID).strip().lower()

    def get_selected_model_id(self, db: Session, provider_id: str | None = None) -> str | None:
        active_provider = (provider_id or self.get_selected_provider_id(db)).strip().lower()
        row = self.get_provider_row(db, active_provider)
        if row.selected_model:
            return row.selected_model
        if active_provider == self.get_selected_provider_id(db):
            return self._get_setting_value(db, AI_SETTING_SELECTED_MODEL)
        return None

    def is_cloud_allowed(self, db: Session) -> bool:
        raw = self._get_setting_value(
            db,
            AI_SETTING_ALLOW_CLOUD,
            "true" if self.factory.settings.ai_allow_cloud_providers else "false",
        )
        return (raw or "true").strip().lower() in {"true", "1", "yes"}

    def is_cloud_fallback_enabled(self, db: Session) -> bool:
        raw = self._get_setting_value(db, AI_SETTING_CLOUD_FALLBACK_ENABLED, "false")
        return (raw or "false").strip().lower() in {"true", "1", "yes"}

    def get_cloud_fallback_provider_id(self, db: Session) -> str | None:
        raw = self._get_setting_value(db, AI_SETTING_CLOUD_FALLBACK_PROVIDER)
        if raw is None or not raw.strip():
            return None
        return raw.strip().lower()

    def _resolve_approved_cloud_fallback(
        self,
        db: Session,
        failed_provider_id: str,
        exc: AIProviderError,
    ) -> tuple[AIProvider, AIProviderConfig] | None:
        """Return an explicitly approved free-tier cloud fallback ONLY when Ollama fails and fallback is opted in."""
        if failed_provider_id != OLLAMA_PROVIDER_ID:
            return None
        if exc.ai_error_code not in _FALLBACK_TRIGGER_CODES:
            return None
        if not self.is_cloud_allowed(db) or not self.is_cloud_fallback_enabled(db):
            return None

        fallback_id = self.get_cloud_fallback_provider_id(db)
        if not fallback_id or fallback_id == failed_provider_id:
            return None
        if not self.registry.has_provider(fallback_id):
            return None

        fb_row = self.get_provider_row(db, fallback_id)
        if fb_row.provider_type != ProviderType.CLOUD.value or not fb_row.is_enabled:
            return None
        if fb_row.requires_api_key and not self.has_provider_credential(fb_row.provider_id):
            return None

        try:
            verify_persisted_row_free_eligible(fb_row)
            if fb_row.provider_id == "openrouter":
                fb_cfg = dict(fb_row.configuration or {})
                if fb_cfg.get("free_models_only") is False:
                    return None
            return self.resolve_provider(db, fb_row.provider_id, require_enabled=True)
        except AIProviderError:
            return None

    def ensure_row_selectable(self, db: Session, row: AIProviderConfig) -> None:
        """Enforce zero-cost eligibility, cloud permission, and enabled state before use."""
        verify_persisted_row_free_eligible(row)
        entry = self.registry.get_entry(row.provider_id)
        if not is_metadata_free_eligible(entry.metadata):
            raise AIProviderError(
                AIErrorCode.PAID_PROVIDER_BLOCKED,
                f"Provider '{row.provider_id}' violates the zero-cost policy.",
                provider_id=row.provider_id,
            )
        if row.provider_type == ProviderType.CLOUD.value and not self.is_cloud_allowed(db):
            raise AIProviderError(
                AIErrorCode.PROVIDER_DISABLED,
                f"Cloud AI provider '{row.provider_id}' is disabled by local preference (ai.allow_cloud_providers=false).",
                provider_id=row.provider_id,
            )
        if not row.is_enabled:
            raise AIProviderError(
                AIErrorCode.PROVIDER_DISABLED,
                f"AI provider '{row.provider_id}' is currently disabled.",
                provider_id=row.provider_id,
            )
        if bool((row.configuration or {}).get("user_disconnected")):
            raise AIProviderError(
                AIErrorCode.PROVIDER_DISABLED,
                f"AI provider '{row.provider_id}' is currently disconnected. Click Connect or Test Connection first.",
                provider_id=row.provider_id,
            )
        if row.requires_api_key and not self.has_provider_credential(row.provider_id):
            raise AIProviderError(
                AIErrorCode.PROVIDER_NOT_CONFIGURED,
                f"{row.provider_name} API key is not configured. Save a valid key in Settings before running requests.",
                provider_id=row.provider_id,
            )

    def resolve_provider(
        self,
        db: Session,
        provider_id: str | None = None,
        *,
        model_override: str | None = None,
        timeout_override: float | None = None,
        require_enabled: bool = True,
    ) -> tuple[AIProvider, AIProviderConfig]:
        """Resolve an eligible AIProvider adapter without ever falling back to paid services."""
        target_id = (provider_id or self.get_selected_provider_id(db)).strip().lower()
        row = self.get_provider_row(db, target_id)

        verify_persisted_row_free_eligible(row)
        if require_enabled:
            self.ensure_row_selectable(db, row)

        effective_model = model_override or row.selected_model
        if not effective_model and target_id == self.get_selected_provider_id(db):
            effective_model = self._get_setting_value(db, AI_SETTING_SELECTED_MODEL)

        provider = self.factory.create_provider(
            row,
            selected_model_override=effective_model,
            timeout_override=timeout_override,
        )
        return provider, row

    async def test_provider_connection(
        self,
        db: Session,
        provider_id: str,
    ) -> AIConnectionTestResult:
        """Execute a real connection test for the given provider (never faking Connected)."""
        provider, row = self.resolve_provider(db, provider_id, require_enabled=False)
        if not row.is_enabled:
            raise AIProviderError(
                AIErrorCode.PROVIDER_DISABLED,
                f"Enable provider '{row.provider_id}' before testing connection.",
                provider_id=row.provider_id,
            )
        return await provider.test_connection()

    async def list_provider_models(
        self,
        db: Session,
        provider_id: str,
    ) -> list[AIModelInfo]:
        provider, _ = self.resolve_provider(db, provider_id, require_enabled=True)
        return await provider.list_models()

    async def generate(
        self,
        db: Session,
        request: AIGenerationRequest,
        *,
        provider_id: str | None = None,
        allow_cloud_fallback: bool = False,
    ) -> AIGenerationResult:
        """Route a unary inference request strictly to the selected free provider (or user-approved fallback)."""
        provider, _ = self.resolve_provider(
            db,
            provider_id,
            model_override=request.model,
            timeout_override=request.timeout_seconds,
            require_enabled=True,
        )
        try:
            return await provider.generate(request)
        except AIProviderError as exc:
            if not allow_cloud_fallback:
                raise
            resolved_fb = self._resolve_approved_cloud_fallback(db, provider.provider_id, exc)
            if resolved_fb is None:
                raise
            fb_provider, _ = resolved_fb
            _audit_manager.record(
                db,
                level=LogLevel.INFO,
                event_type="ai.cloud_fallback_used",
                message=(
                    f"Falling back from local '{provider.provider_id}' to explicitly approved "
                    f"free cloud provider '{fb_provider.provider_id}' ({exc.ai_error_code.value})."
                ),
                metadata={
                    "fallback_from": provider.provider_id,
                    "fallback_to": fb_provider.provider_id,
                    "reason": exc.ai_error_code.value,
                },
            )
            fb_request = replace(request, model=None)
            fb_result = await fb_provider.generate(fb_request)
            fb_meta = dict(fb_result.raw_metadata or {})
            fb_meta.update(
                {
                    "fallback_used": True,
                    "fallback_from": provider.provider_id,
                    "fallback_reason": exc.ai_error_code.value,
                }
            )
            return replace(fb_result, raw_metadata=fb_meta)

    async def generate_stream(
        self,
        db: Session,
        request: AIGenerationRequest,
        *,
        provider_id: str | None = None,
        allow_cloud_fallback: bool = False,
    ) -> AsyncIterator[AIStreamChunk]:
        """Route a streaming inference request strictly to the selected free provider."""
        provider, _ = self.resolve_provider(
            db,
            provider_id,
            model_override=request.model,
            timeout_override=request.timeout_seconds,
            require_enabled=True,
        )
        emitted_any = False
        try:
            async for chunk in provider.generate_stream(request):
                emitted_any = True
                yield chunk
            return
        except AIProviderError as exc:
            if emitted_any or not allow_cloud_fallback:
                raise
            resolved_fb = self._resolve_approved_cloud_fallback(db, provider.provider_id, exc)
            if resolved_fb is None:
                raise
            fb_provider, _ = resolved_fb
            _audit_manager.record(
                db,
                level=LogLevel.INFO,
                event_type="ai.cloud_fallback_used",
                message=(
                    f"Streaming fallback from local '{provider.provider_id}' to explicitly approved "
                    f"free cloud provider '{fb_provider.provider_id}' ({exc.ai_error_code.value})."
                ),
                metadata={
                    "fallback_from": provider.provider_id,
                    "fallback_to": fb_provider.provider_id,
                    "reason": exc.ai_error_code.value,
                },
            )
            fb_request = replace(request, model=None)
            async for chunk in fb_provider.generate_stream(fb_request):
                yield chunk

    async def pull_model(
        self,
        db: Session,
        provider_id: str,
        model_id: str,
        *,
        confirm_download: bool,
    ) -> AIModelPullResult:
        provider, _ = self.resolve_provider(db, provider_id, require_enabled=True)
        return await provider.pull_model(model_id, confirm_download=confirm_download)

    async def pull_model_stream(
        self,
        db: Session,
        provider_id: str,
        model_id: str,
        *,
        confirm_download: bool,
        cancel_event: object | None = None,
    ) -> AsyncIterator[AIModelPullProgress]:
        provider, _ = self.resolve_provider(db, provider_id, require_enabled=True)
        if provider_id.strip().lower() == OLLAMA_PROVIDER_ID:
            async for frame in provider.pull_model_stream(  # type: ignore[call-arg]
                model_id,
                confirm_download=confirm_download,
                cancel_event=cancel_event,
            ):
                yield frame
            return
        async for frame in provider.pull_model_stream(model_id, confirm_download=confirm_download):
            yield frame

    async def delete_model(
        self,
        db: Session,
        provider_id: str,
        model_id: str,
        *,
        confirm_delete: bool,
    ) -> AIModelDeleteResult:
        provider, _ = self.resolve_provider(db, provider_id, require_enabled=True)
        return await provider.delete_model(model_id, confirm_delete=confirm_delete)
