"""Phase 11 Memory System API endpoints (/api/v1/memory)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_db_session,
    get_memory_service,
    get_pagination_params,
)
from app.core.constants import MemoryCategory
from app.memory.memory_service import MemoryService
from app.memory.schemas import (
    MemoryCategoriesResponse,
    MemoryClearAllRequest,
    MemoryClearAllResponse,
    MemoryClearTemporaryResponse,
    MemoryCreateRequest,
    MemoryDeleteResponse,
    MemoryDetailResponse,
    MemoryExtractionRequest,
    MemoryExtractionResponse,
    MemoryResponse,
    MemorySearchResponse,
    MemorySettingsResponse,
    MemorySettingsUpdateRequest,
    MemoryStatisticsResponse,
    MemoryUpdateRequest,
)
from app.schemas.common import PaginatedResponse, PaginationParams

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedResponse[MemoryResponse],
    summary="List stored memories with category and approval filters",
)
def list_memories_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    category: Annotated[MemoryCategory | None, Query()] = None,
    approved: Annotated[bool | None, Query()] = None,
    archived: Annotated[bool | None, Query()] = False,
    important: Annotated[bool | None, Query()] = None,
    include_expired: Annotated[bool, Query()] = False,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> PaginatedResponse[MemoryResponse]:
    """List personal/project/workflow/temporary memories respecting user filters."""
    items, total = service.list_memories(
        db,
        category=category,
        approved=approved,
        archived=archived,
        important=important,
        include_expired=include_expired,
        query=q,
        limit=pagination.limit,
        offset=pagination.offset,
    )
    return PaginatedResponse(
        items=items,
        total=total,
        limit=pagination.limit,
        offset=pagination.offset,
    )


@router.get(
    "/categories",
    response_model=MemoryCategoriesResponse,
    summary="List memory categories and isolated system knowledge",
)
def list_memory_categories_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryCategoriesResponse:
    """Return memory categories with active/pending/archived counts and separated system knowledge."""
    return service.get_categories(db)


@router.get(
    "/search",
    response_model=MemorySearchResponse,
    summary="Search and rank active memories by relevance, importance, and recency",
)
def search_memories_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
    q: Annotated[str, Query(max_length=300)] = "",
    category: Annotated[MemoryCategory | None, Query()] = None,
    include_unapproved: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> MemorySearchResponse:
    """Run deterministic keyword and weighted ranking search over active memories."""
    return service.search_memories(
        db,
        query=q,
        category=category,
        include_unapproved=include_unapproved,
        limit=limit,
    )


@router.get(
    "/statistics",
    response_model=MemoryStatisticsResponse,
    summary="Get memory inventory and category counts",
)
def get_memory_statistics_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryStatisticsResponse:
    """Return real counts across active, approved, archived, temporary, and expiring memories."""
    return service.get_statistics(db)


@router.get(
    "/settings",
    response_model=MemorySettingsResponse,
    summary="Get effective memory storage, extraction, and TTL settings",
)
def get_memory_settings_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemorySettingsResponse:
    """Return active memory configuration combining Settings defaults and AppSetting overrides."""
    return service.get_settings(db)


@router.put(
    "/settings",
    response_model=MemorySettingsResponse,
    summary="Update user memory preferences in AppSetting",
)
def update_memory_settings_endpoint(
    payload: MemorySettingsUpdateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemorySettingsResponse:
    """Persist memory preferences into existing AppSetting storage."""
    return service.update_settings(db, payload)


@router.post(
    "/extract",
    response_model=MemoryExtractionResponse,
    summary="Extract candidate memories from a completed conversation or execution",
)
def extract_memories_endpoint(
    payload: MemoryExtractionRequest,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryExtractionResponse:
    """Run controlled candidate extraction with secret blocking and approval policies."""
    return service.extract_memories(db, payload)


@router.post(
    "/cleanup",
    response_model=MemoryClearTemporaryResponse,
    summary="Purge expired temporary memories",
)
def cleanup_expired_memories_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryClearTemporaryResponse:
    """Delete any expired temporary memories immediately."""
    return service.cleanup_expired(db)


@router.delete(
    "/temporary",
    response_model=MemoryClearTemporaryResponse,
    summary="Clear temporary context memories (requires explicit confirm=true)",
)
def clear_temporary_memories_endpoint(
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
    confirm: Annotated[bool, Query()] = False,
) -> MemoryClearTemporaryResponse:
    """Delete all temporary memories when explicitly confirmed."""
    return service.clear_temporary(db, confirm=confirm)


@router.post(
    "/clear-all",
    response_model=MemoryClearAllResponse,
    summary="Erase all stored memories permanently with explicit confirmation phrase",
)
def clear_all_memories_endpoint(
    payload: MemoryClearAllRequest,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryClearAllResponse:
    """Permanently delete every memory and access log after explicit confirmation."""
    return service.clear_all(db, payload)


@router.post(
    "",
    response_model=MemoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a structured memory entry",
)
def create_memory_endpoint(
    payload: MemoryCreateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryResponse:
    """Create a validated, secret-checked, deduplicated memory record."""
    return service.create_memory(db, payload)


@router.get(
    "/{memory_id}",
    response_model=MemoryDetailResponse,
    summary="Inspect a single memory and its recent non-content access logs",
)
def get_memory_endpoint(
    memory_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryDetailResponse:
    """Return memory metadata, timestamps, source, and recent access trace."""
    return service.get_memory_detail(db, memory_id)


@router.patch(
    "/{memory_id}",
    response_model=MemoryResponse,
    summary="Edit memory text, category, approval, importance, or expiration",
)
def update_memory_endpoint(
    memory_id: UUID,
    payload: MemoryUpdateRequest,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryResponse:
    """Update an existing memory while re-running secret and duplicate validation."""
    return service.update_memory(db, memory_id, payload)


@router.delete(
    "/{memory_id}",
    response_model=MemoryDeleteResponse,
    summary="Permanently delete a memory and remove it from active retrieval",
)
def delete_memory_endpoint(
    memory_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryDeleteResponse:
    """Permanently delete a memory so it cannot reappear in search or AI context."""
    return service.delete_memory(db, memory_id)


@router.post(
    "/{memory_id}/archive",
    response_model=MemoryResponse,
    summary="Archive a memory out of active retrieval",
)
def archive_memory_endpoint(
    memory_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryResponse:
    """Archive a memory cleanly without deleting it."""
    return service.archive_memory(db, memory_id)


@router.post(
    "/{memory_id}/restore",
    response_model=MemoryResponse,
    summary="Restore an archived memory back into active storage",
)
def restore_memory_endpoint(
    memory_id: UUID,
    db: Annotated[Session, Depends(get_db_session)],
    service: Annotated[MemoryService, Depends(get_memory_service)],
) -> MemoryResponse:
    """Restore a previously archived memory."""
    return service.restore_memory(db, memory_id)
