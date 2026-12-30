"""Central MemoryManager controlling validation, policies, retrieval, expiration, and events."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.constants import (
    MemoryAccessType,
    MemoryCategory,
    MemoryErrorCode,
    OrchestrationIntent,
    SettingValueType,
)
from app.events.event_manager import EventManager
from app.events.event_types import EventType
from app.memory.exceptions import MemoryError
from app.memory.memory_classifier import MemoryClassifier
from app.memory.memory_context import MemoryContextBuilder
from app.memory.memory_decay import compute_expires_at, purge_expired_memories
from app.memory.memory_events import MemoryEventPublisher
from app.memory.memory_extractor import MemoryExtractor
from app.memory.memory_policy import MemoryPolicyEngine
from app.memory.memory_ranker import MemoryRanker, ScoredMemory
from app.memory.memory_retriever import MemoryRetriever
from app.memory.memory_store import MemoryStore
from app.memory.memory_validator import MemoryValidator
from app.memory.schemas import (
    MemoryClearAllRequest,
    MemoryContextPackage,
    MemoryCreateRequest,
    MemoryExtractionRequest,
    MemoryExtractionResponse,
    MemorySettingsResponse,
    MemorySettingsUpdateRequest,
    MemoryUpdateRequest,
)
from app.models.app_setting import AppSetting
from app.models.integration import IntegrationConnection
from app.models.memory import Memory
from app.models.tool import Tool
from app.models.workflow import Workflow
from app.schemas.settings import SettingPutRequest
from app.services import settings_service
from app.utils.datetime_utils import utc_now

_SETTING_MEMORY_ENABLED = "memory.enabled"
_SETTING_AUTO_EXTRACT = "memory.auto_extract_enabled"
_SETTING_TEMP_TTL = "memory.temporary_ttl_seconds"
_SETTING_RETENTION_DAYS = "memory.retention_days"
_SETTING_REQUIRE_APPROVAL = "memory.require_approval_for_persistent"


class MemoryManager:
    """Single authorized controller over all memory storage, retrieval, expiration, and context."""

    def __init__(
        self,
        *,
        settings: Settings,
        event_manager: EventManager | None = None,
    ) -> None:
        self._settings = settings
        self._events = MemoryEventPublisher(event_manager)
        self._policy = MemoryPolicyEngine()
        self._classifier = MemoryClassifier()
        self._validator = MemoryValidator(self._policy)
        self._store = MemoryStore()
        self._ranker = MemoryRanker()
        self._retriever = MemoryRetriever(
            store=self._store,
            ranker=self._ranker,
            events=self._events,
        )
        self._context_builder = MemoryContextBuilder(self._retriever)
        self._extractor = MemoryExtractor(
            store=self._store,
            validator=self._validator,
            classifier=self._classifier,
            events=self._events,
        )

    @property
    def settings(self) -> Settings:
        return self._settings

    def _read_setting_bool(self, db: Session, key: str, default: bool) -> bool:
        row = db.scalar(select(AppSetting).where(AppSetting.key == key))
        if row is None or row.value is None:
            return default
        return row.value.strip().lower() in {"true", "1", "yes", "on"}

    def _read_setting_int(self, db: Session, key: str, default: int) -> int:
        row = db.scalar(select(AppSetting).where(AppSetting.key == key))
        if row is None or row.value is None:
            return default
        try:
            return int(row.value.strip())
        except ValueError:
            return default

    def get_effective_settings(self, db: Session) -> MemorySettingsResponse:
        """Resolve memory runtime settings combining config defaults and AppSetting overrides."""
        return MemorySettingsResponse(
            enabled=self._read_setting_bool(db, _SETTING_MEMORY_ENABLED, self._settings.memory_enabled),
            auto_extract_enabled=self._read_setting_bool(
                db, _SETTING_AUTO_EXTRACT, self._settings.memory_auto_extract_enabled
            ),
            temporary_ttl_seconds=max(
                60,
                self._read_setting_int(db, _SETTING_TEMP_TTL, self._settings.memory_temporary_ttl_seconds),
            ),
            retention_days=max(
                1,
                self._read_setting_int(db, _SETTING_RETENTION_DAYS, self._settings.memory_retention_days),
            ),
            require_approval_for_persistent=self._read_setting_bool(
                db,
                _SETTING_REQUIRE_APPROVAL,
                self._settings.memory_require_approval_for_persistent,
            ),
            max_context_items=self._settings.memory_max_context_items,
            max_context_chars=self._settings.memory_max_context_chars,
        )

    def update_effective_settings(
        self,
        db: Session,
        payload: MemorySettingsUpdateRequest,
    ) -> MemorySettingsResponse:
        """Persist user memory settings cleanly into AppSetting without duplicating config tables."""
        updates: list[tuple[str, SettingValueType, str, str]] = []
        if payload.enabled is not None:
            updates.append(
                (
                    _SETTING_MEMORY_ENABLED,
                    SettingValueType.BOOLEAN,
                    "true" if payload.enabled else "false",
                    "Enable or disable personal memory storage and AI retrieval.",
                )
            )
        if payload.auto_extract_enabled is not None:
            updates.append(
                (
                    _SETTING_AUTO_EXTRACT,
                    SettingValueType.BOOLEAN,
                    "true" if payload.auto_extract_enabled else "false",
                    "Automatically propose structured memory candidates when tasks finish.",
                )
            )
        if payload.temporary_ttl_seconds is not None:
            updates.append(
                (
                    _SETTING_TEMP_TTL,
                    SettingValueType.INTEGER,
                    str(payload.temporary_ttl_seconds),
                    "Default expiration TTL in seconds for temporary context memories.",
                )
            )
        if payload.retention_days is not None:
            updates.append(
                (
                    _SETTING_RETENTION_DAYS,
                    SettingValueType.INTEGER,
                    str(payload.retention_days),
                    "Retention window in days for unapproved candidate memories.",
                )
            )
        if payload.require_approval_for_persistent is not None:
            updates.append(
                (
                    _SETTING_REQUIRE_APPROVAL,
                    SettingValueType.BOOLEAN,
                    "true" if payload.require_approval_for_persistent else "false",
                    "Require explicit user confirmation before persistent memories enter AI context.",
                )
            )

        for key, val_type, val_str, desc in updates:
            settings_service.upsert_setting(
                db,
                key,
                SettingPutRequest(value=val_str, value_type=val_type, description=desc),
            )
        return self.get_effective_settings(db)

    def _ensure_memory_enabled(self, db: Session) -> MemorySettingsResponse:
        cfg = self.get_effective_settings(db)
        if not cfg.enabled:
            raise MemoryError(
                MemoryErrorCode.MEMORY_DISABLED,
                "Personal memory subsystem is currently disabled in application settings.",
            )
        return cfg

    def create_memory(
        self,
        db: Session,
        payload: MemoryCreateRequest,
        *,
        access_source: str = "user_api",
    ) -> Memory:
        cfg = self._ensure_memory_enabled(db)
        validated = self._validator.validate_create(
            category=payload.category,
            memory_type=payload.memory_type,
            title=payload.title,
            content=payload.content,
            source_type=payload.source_type,
            source_reference=payload.source_reference,
            importance_score=payload.importance_score,
            confidence_score=payload.confidence_score,
            is_important=payload.is_important,
            explicit_approval=payload.is_user_approved,
            require_approval_for_persistent=cfg.require_approval_for_persistent,
            metadata=payload.metadata,
            is_automatic_extraction=False,
        )

        dup = self._store.find_duplicate(
            db,
            category=validated.category,
            content_hash=validated.content_hash,
        )
        if dup is not None:
            raise MemoryError(
                MemoryErrorCode.DUPLICATE_MEMORY,
                f"A matching memory already exists in category '{validated.category.value}'.",
                details={"existing_memory_id": str(dup.id)},
            )

        expires_at = compute_expires_at(
            category=validated.category,
            explicit_expires_at=payload.expires_at,
            ttl_seconds=payload.ttl_seconds,
            default_temporary_ttl_seconds=cfg.temporary_ttl_seconds,
        )
        row = self._store.create_memory(
            db,
            memory_type=validated.memory_type.value,
            category=validated.category.value,
            title=validated.title,
            content=validated.content,
            normalized_content=validated.normalized_content,
            content_hash=validated.content_hash,
            source_type=validated.source_type.value,
            source_reference=validated.source_reference,
            confidence_score=validated.confidence_score,
            importance_score=validated.importance_score,
            is_user_approved=validated.policy_decision.is_user_approved,
            is_important=validated.is_important,
            metadata_json=validated.metadata,
            expires_at=expires_at,
        )
        self._store.record_access(
            db,
            row,
            access_type=MemoryAccessType.CREATE,
            access_source=access_source,
        )
        self._events.emit(
            EventType.MEMORY_CREATED,
            memory_id=row.id,
            category=row.category,
            extra={"approved": row.is_user_approved},
        )
        return row

    def get_memory(
        self,
        db: Session,
        memory_id: UUID,
        *,
        record_access: bool = True,
        access_source: str = "user_api",
    ) -> Memory:
        purge_expired_memories(db)
        row = self._store.get_by_id(db, memory_id, include_logs=True)
        if record_access:
            self._store.record_access(
                db,
                row,
                access_type=MemoryAccessType.READ,
                access_source=access_source,
            )
            row = self._store.get_by_id(db, memory_id, include_logs=True)
        return row

    def list_memories(
        self,
        db: Session,
        *,
        category: MemoryCategory | None = None,
        approved: bool | None = None,
        archived: bool | None = None,
        important: bool | None = None,
        include_expired: bool = False,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Memory], int]:
        if not include_expired:
            purge_expired_memories(db)
        return self._store.list_memories(
            db,
            category=category,
            approved=approved,
            archived=archived,
            important=important,
            include_expired=include_expired,
            query=query,
            limit=limit,
            offset=offset,
        )

    def search_memories(
        self,
        db: Session,
        *,
        query: str,
        category: MemoryCategory | None = None,
        include_unapproved: bool = False,
        limit: int = 20,
    ) -> list[ScoredMemory]:
        return self._retriever.retrieve(
            db,
            query=query,
            category=category,
            include_unapproved=include_unapproved,
            limit=limit,
            access_source="api_search",
            record_access=True,
            require_keyword_match_when_query_present=bool(query.strip()),
        )

    def update_memory(
        self,
        db: Session,
        memory_id: UUID,
        payload: MemoryUpdateRequest,
        *,
        access_source: str = "user_api",
    ) -> Memory:
        row = self._store.get_by_id(db, memory_id)
        target_cat = payload.category or MemoryCategory(row.category)
        if target_cat == MemoryCategory.SYSTEM_KNOWLEDGE:
            raise MemoryError(
                MemoryErrorCode.INVALID_MEMORY_CATEGORY,
                "Personal memories cannot be moved into system_knowledge.",
            )

        next_title = payload.title if payload.title is not None else row.title
        next_content = payload.content if payload.content is not None else row.content
        safe_title, safe_content, normalized, content_hash = self._validator.validate_update_fields(
            category=target_cat,
            title=next_title,
            content=next_content,
        )
        dup = self._store.find_duplicate(
            db,
            category=target_cat,
            content_hash=content_hash,
            exclude_id=row.id,
        )
        if dup is not None:
            raise MemoryError(
                MemoryErrorCode.DUPLICATE_MEMORY,
                "Updated content duplicates an existing memory in this category.",
                details={"existing_memory_id": str(dup.id)},
            )

        row.category = target_cat.value
        row.title = safe_title
        row.content = safe_content
        row.normalized_content = normalized
        row.content_hash = content_hash

        if payload.importance_score is not None:
            row.importance_score = round(payload.importance_score, 3)
        if payload.is_important is not None:
            row.is_important = payload.is_important
            if row.is_important and row.importance_score < 0.85:
                row.importance_score = 0.85
        if payload.is_user_approved is not None:
            row.is_user_approved = payload.is_user_approved
        if payload.clear_expiration:
            row.expires_at = None
        elif payload.expires_at is not None:
            row.expires_at = payload.expires_at
        if payload.metadata is not None:
            row.metadata_json = dict(payload.metadata)
        row.updated_at = utc_now()

        db.commit()
        db.refresh(row)
        self._store.record_access(
            db,
            row,
            access_type=MemoryAccessType.UPDATE,
            access_source=access_source,
        )
        self._events.emit(
            EventType.MEMORY_UPDATED,
            memory_id=row.id,
            category=row.category,
            extra={"approved": row.is_user_approved, "important": row.is_important},
        )
        return row

    def archive_memory(self, db: Session, memory_id: UUID) -> Memory:
        row = self._store.get_by_id(db, memory_id)
        row.is_archived = True
        row.updated_at = utc_now()
        db.commit()
        db.refresh(row)
        self._store.record_access(
            db,
            row,
            access_type=MemoryAccessType.ARCHIVE,
            access_source="user_api",
        )
        self._events.emit(
            EventType.MEMORY_ARCHIVED,
            memory_id=row.id,
            category=row.category,
            extra={"archived": True},
        )
        return row

    def restore_memory(self, db: Session, memory_id: UUID) -> Memory:
        row = self._store.get_by_id(db, memory_id)
        row.is_archived = False
        row.updated_at = utc_now()
        db.commit()
        db.refresh(row)
        self._store.record_access(
            db,
            row,
            access_type=MemoryAccessType.RESTORE,
            access_source="user_api",
        )
        self._events.emit(
            EventType.MEMORY_UPDATED,
            memory_id=row.id,
            category=row.category,
            extra={"archived": False},
        )
        return row

    def delete_memory(self, db: Session, memory_id: UUID) -> UUID:
        row = self._store.get_by_id(db, memory_id)
        cat = row.category
        deleted_id = self._store.delete_memory(db, row)
        self._events.emit(
            EventType.MEMORY_DELETED,
            memory_id=deleted_id,
            category=cat,
        )
        return deleted_id

    def clear_temporary_memories(self, db: Session) -> int:
        deleted = self._store.clear_temporary_memories(db)
        self._events.emit(
            EventType.MEMORY_DELETED,
            category=MemoryCategory.TEMPORARY_CONTEXT.value,
            extra={"scope": "temporary", "deleted_count": deleted},
        )
        return deleted

    def clear_all_memories(self, db: Session, payload: MemoryClearAllRequest) -> int:
        if not payload.confirm or payload.confirmation_phrase.strip().upper() != "CLEAR ALL MEMORIES":
            raise MemoryError(
                MemoryErrorCode.MEMORY_APPROVAL_REQUIRED,
                "Clearing all memories requires confirm=true and confirmation_phrase='CLEAR ALL MEMORIES'.",
            )
        deleted = self._store.clear_all_memories(db)
        self._events.emit(
            EventType.MEMORY_DELETED,
            extra={"scope": "all", "deleted_count": deleted},
        )
        return deleted

    def cleanup_expired_memories(self, db: Session) -> int:
        deleted = purge_expired_memories(db)
        if deleted > 0:
            self._events.emit(
                EventType.MEMORY_DELETED,
                category=MemoryCategory.TEMPORARY_CONTEXT.value,
                extra={"scope": "expired", "deleted_count": deleted},
            )
        return deleted

    def extract_candidates(
        self,
        db: Session,
        payload: MemoryExtractionRequest,
        *,
        respect_auto_extract_flag: bool = False,
    ) -> MemoryExtractionResponse:
        cfg = self.get_effective_settings(db)
        if not cfg.enabled:
            raise MemoryError(
                MemoryErrorCode.MEMORY_DISABLED,
                "Personal memory subsystem is disabled.",
            )
        if respect_auto_extract_flag and not cfg.auto_extract_enabled:
            return MemoryExtractionResponse(
                extracted_count=0,
                skipped_duplicate_count=0,
                blocked_sensitive_count=0,
                blocked_untrusted_count=0,
                candidates=[],
            )
        if payload.conversation_id is not None:
            return self._extractor.extract_from_conversation(
                db,
                payload.conversation_id,
                temporary_ttl_seconds=cfg.temporary_ttl_seconds,
                require_approval_for_persistent=cfg.require_approval_for_persistent,
                approve_immediately=payload.approve_immediately,
            )
        if payload.execution_id is not None:
            return self._extractor.extract_from_execution(
                db,
                payload.execution_id,
                temporary_ttl_seconds=cfg.temporary_ttl_seconds,
                require_approval_for_persistent=cfg.require_approval_for_persistent,
                approve_immediately=payload.approve_immediately,
            )
        raise MemoryError(
            MemoryErrorCode.INVALID_MEMORY_CATEGORY,
            "Provide either conversation_id or execution_id for memory extraction.",
        )

    def build_orchestration_context(
        self,
        db: Session,
        *,
        query: str,
        intent: OrchestrationIntent | None = None,
    ) -> MemoryContextPackage:
        cfg = self.get_effective_settings(db)
        return self._context_builder.build_context_package(
            db,
            memory_enabled=cfg.enabled,
            query=query,
            intent=intent,
            max_items=cfg.max_context_items,
            max_chars=cfg.max_context_chars,
        )

    def get_statistics(self, db: Session) -> dict[str, int]:
        purge_expired_memories(db)
        return self._store.get_statistics(db)

    def get_separated_system_knowledge(self, db: Session) -> dict[str, Any]:
        """Return read-only runtime capability knowledge strictly isolated from personal memories."""
        total_tools = int(db.scalar(select(func.count()).select_from(Tool)) or 0)
        enabled_tools = int(
            db.scalar(select(func.count()).select_from(Tool).where(Tool.enabled.is_(True))) or 0
        )
        connected_integrations = list(
            db.scalars(
                select(IntegrationConnection).where(IntegrationConnection.connection_status == "connected")
            ).all()
        )
        reusable_workflows = int(
            db.scalar(select(func.count()).select_from(Workflow).where(Workflow.enabled.is_(True))) or 0
        )
        return {
            "total_registered_tools": total_tools,
            "enabled_tools": enabled_tools,
            "connected_integrations": [
                {"provider": c.provider, "account": c.account_identifier}
                for c in connected_integrations
            ],
            "enabled_workflows_count": reusable_workflows,
            "isolated_from_personal_memory": True,
        }
