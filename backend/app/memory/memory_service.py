"""Application service exposing Phase 11 memory CRUD, search, categories, and settings."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import MemoryCategory
from app.memory.memory_manager import MemoryManager
from app.memory.schemas import (
    MemoryCategoriesResponse,
    MemoryCategoryInfo,
    MemoryClearAllRequest,
    MemoryClearAllResponse,
    MemoryClearTemporaryResponse,
    MemoryCreateRequest,
    MemoryDeleteResponse,
    MemoryDetailResponse,
    MemoryExtractionRequest,
    MemoryExtractionResponse,
    MemoryRankedItem,
    MemoryResponse,
    MemorySearchResponse,
    MemorySettingsResponse,
    MemorySettingsUpdateRequest,
    MemoryStatisticsResponse,
    MemoryUpdateRequest,
)
from app.models.memory import Memory

_CATEGORY_META: tuple[tuple[MemoryCategory, str, str, bool], ...] = (
    (
        MemoryCategory.USER_PREFERENCES,
        "User Preferences",
        "Communication style, notification preferences, default apps, and confirmation preferences.",
        True,
    ),
    (
        MemoryCategory.PERSONAL_CONTEXT,
        "Personal Context",
        "User-approved recurring workspace habits, tools, and frequently used environments.",
        True,
    ),
    (
        MemoryCategory.PROJECT_MEMORY,
        "Project Memory",
        "Repository names, tech stacks, directories, and project-specific instructions.",
        True,
    ),
    (
        MemoryCategory.WORKFLOW_MEMORY,
        "Workflow Memory",
        "Validated task combinations, reusable sequences, and previously resolved execution patterns.",
        True,
    ),
    (
        MemoryCategory.TEMPORARY_CONTEXT,
        "Temporary Context",
        "Short-lived conversation or file context with automatic expiration.",
        False,
    ),
    (
        MemoryCategory.SYSTEM_KNOWLEDGE,
        "System Knowledge",
        "Read-only registered tools, integrations, and workflows strictly isolated from personal memory.",
        False,
    ),
)


class MemoryService:
    """High-level façade backing /api/v1/memory routes."""

    def __init__(self, manager: MemoryManager) -> None:
        self._manager = manager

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
    ) -> tuple[list[MemoryResponse], int]:
        rows, total = self._manager.list_memories(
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
        return [MemoryResponse.model_validate(row) for row in rows], total

    def get_memory_detail(self, db: Session, memory_id: UUID) -> MemoryDetailResponse:
        row = self._manager.get_memory(db, memory_id, record_access=True)
        payload = MemoryResponse.model_validate(row).model_dump()
        payload["recent_access_logs"] = list(row.access_logs[:15])
        return MemoryDetailResponse.model_validate(payload)

    def create_memory(self, db: Session, payload: MemoryCreateRequest) -> MemoryResponse:
        row = self._manager.create_memory(db, payload)
        return MemoryResponse.model_validate(row)

    def update_memory(
        self, db: Session, memory_id: UUID, payload: MemoryUpdateRequest
    ) -> MemoryResponse:
        row = self._manager.update_memory(db, memory_id, payload)
        return MemoryResponse.model_validate(row)

    def archive_memory(self, db: Session, memory_id: UUID) -> MemoryResponse:
        return MemoryResponse.model_validate(self._manager.archive_memory(db, memory_id))

    def restore_memory(self, db: Session, memory_id: UUID) -> MemoryResponse:
        return MemoryResponse.model_validate(self._manager.restore_memory(db, memory_id))

    def delete_memory(self, db: Session, memory_id: UUID) -> MemoryDeleteResponse:
        deleted_id = self._manager.delete_memory(db, memory_id)
        return MemoryDeleteResponse(deleted=True, memory_id=deleted_id)

    def search_memories(
        self,
        db: Session,
        *,
        query: str,
        category: MemoryCategory | None = None,
        include_unapproved: bool = False,
        limit: int = 20,
    ) -> MemorySearchResponse:
        scored = self._manager.search_memories(
            db,
            query=query,
            category=category,
            include_unapproved=include_unapproved,
            limit=limit,
        )
        return MemorySearchResponse(
            query=query,
            category=category,
            total=len(scored),
            items=[
                MemoryRankedItem(
                    memory=MemoryResponse.model_validate(item.memory),
                    score=item.score,
                    matched_terms=item.matched_terms,
                )
                for item in scored
            ],
        )

    def get_categories(self, db: Session) -> MemoryCategoriesResponse:
        self._manager.cleanup_expired_memories(db)
        rows = list(db.scalars(select(Memory)).all())
        categories_out: list[MemoryCategoryInfo] = []
        for cat, label, desc, req_app in _CATEGORY_META:
            cat_rows = [r for r in rows if r.category == cat.value]
            categories_out.append(
                MemoryCategoryInfo(
                    category=cat,
                    label=label,
                    description=desc,
                    requires_approval_by_default=req_app,
                    active_count=sum(1 for r in cat_rows if not r.is_archived and r.is_user_approved),
                    pending_approval_count=sum(
                        1 for r in cat_rows if not r.is_archived and not r.is_user_approved
                    ),
                    archived_count=sum(1 for r in cat_rows if r.is_archived),
                )
            )
        return MemoryCategoriesResponse(
            categories=categories_out,
            system_knowledge=self._manager.get_separated_system_knowledge(db),
        )

    def get_statistics(self, db: Session) -> MemoryStatisticsResponse:
        stats = self._manager.get_statistics(db)
        return MemoryStatisticsResponse(**stats)

    def get_settings(self, db: Session) -> MemorySettingsResponse:
        return self._manager.get_effective_settings(db)

    def update_settings(
        self, db: Session, payload: MemorySettingsUpdateRequest
    ) -> MemorySettingsResponse:
        return self._manager.update_effective_settings(db, payload)

    def extract_memories(
        self, db: Session, payload: MemoryExtractionRequest
    ) -> MemoryExtractionResponse:
        return self._manager.extract_candidates(db, payload, respect_auto_extract_flag=False)

    def clear_temporary(self, db: Session, *, confirm: bool) -> MemoryClearTemporaryResponse:
        if not confirm:
            from app.core.constants import MemoryErrorCode
            from app.memory.exceptions import MemoryError

            raise MemoryError(
                MemoryErrorCode.MEMORY_APPROVAL_REQUIRED,
                "Clearing temporary memories requires explicit confirmation (?confirm=true).",
            )
        deleted = self._manager.clear_temporary_memories(db)
        return MemoryClearTemporaryResponse(deleted_count=deleted)

    def clear_all(self, db: Session, payload: MemoryClearAllRequest) -> MemoryClearAllResponse:
        deleted = self._manager.clear_all_memories(db, payload)
        return MemoryClearAllResponse(deleted_count=deleted)

    def cleanup_expired(self, db: Session) -> MemoryClearTemporaryResponse:
        return MemoryClearTemporaryResponse(deleted_count=self._manager.cleanup_expired_memories(db))
