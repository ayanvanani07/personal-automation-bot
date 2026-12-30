"""Pydantic v2 request and response contracts for Phase 11 Memory operations."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import (
    MemoryAccessType,
    MemoryCategory,
    MemorySourceType,
    MemoryType,
)


class MemoryCreateRequest(BaseModel):
    """Create a structured memory entry with explicit policy & validation checks."""

    category: MemoryCategory
    memory_type: MemoryType | None = None
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=2000)
    source_type: MemorySourceType = MemorySourceType.USER_INPUT
    source_reference: str | None = Field(default=None, max_length=255)
    importance_score: float = Field(default=0.6, ge=0.0, le=1.0)
    confidence_score: float = Field(default=1.0, ge=0.0, le=1.0)
    is_important: bool = False
    is_user_approved: bool | None = None
    ttl_seconds: int | None = Field(default=None, ge=60, le=31_536_000)
    expires_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title", "content")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned


class MemoryUpdateRequest(BaseModel):
    """Partial user update for an existing memory record."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    category: MemoryCategory | None = None
    importance_score: float | None = Field(default=None, ge=0.0, le=1.0)
    is_important: bool | None = None
    is_user_approved: bool | None = None
    expires_at: datetime | None = None
    clear_expiration: bool = False
    metadata: dict[str, Any] | None = None


class MemoryAccessLogResponse(BaseModel):
    """Non-content audit trace item for a single memory access event."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    memory_id: UUID
    access_type: MemoryAccessType
    access_source: str
    accessed_at: datetime


class MemoryResponse(BaseModel):
    """Serialized memory record returned by /api/v1/memory endpoints."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    memory_type: MemoryType
    category: MemoryCategory
    title: str
    content: str
    normalized_content: str
    source_type: MemorySourceType
    source_reference: str | None
    confidence_score: float
    importance_score: float
    relevance_score: float
    is_user_approved: bool
    is_important: bool
    is_archived: bool
    metadata: dict[str, Any] = Field(default_factory=dict, validation_alias="metadata_json")
    expires_at: datetime | None
    last_accessed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MemoryDetailResponse(MemoryResponse):
    """Single memory item accompanied by recent access history."""

    recent_access_logs: list[MemoryAccessLogResponse] = Field(default_factory=list)


class MemoryRankedItem(BaseModel):
    """Search or retrieval result with deterministic ranking breakdown."""

    memory: MemoryResponse
    score: float = Field(..., ge=0.0, le=2.0)
    matched_terms: list[str] = Field(default_factory=list)


class MemorySearchResponse(BaseModel):
    """Search response containing scored active memories."""

    query: str
    category: MemoryCategory | None = None
    total: int = Field(..., ge=0)
    items: list[MemoryRankedItem] = Field(default_factory=list)


class MemoryCategoryInfo(BaseModel):
    """Category summary metadata and counts."""

    category: MemoryCategory
    label: str
    description: str
    requires_approval_by_default: bool
    active_count: int = 0
    pending_approval_count: int = 0
    archived_count: int = 0


class MemoryCategoriesResponse(BaseModel):
    """All memory categories plus strictly separated read-only system knowledge."""

    categories: list[MemoryCategoryInfo] = Field(default_factory=list)
    system_knowledge: dict[str, Any] = Field(default_factory=dict)


class MemoryExtractionRequest(BaseModel):
    """Request to run controlled extraction from a conversation or execution."""

    conversation_id: UUID | None = None
    execution_id: UUID | None = None
    approve_immediately: bool = False


class MemoryExtractionCandidate(BaseModel):
    """Classified candidate evaluated during controlled extraction."""

    category: MemoryCategory
    memory_type: MemoryType
    title: str
    content: str
    source_type: MemorySourceType
    source_reference: str | None = None
    confidence_score: float
    importance_score: float
    temporary: bool = False
    stored_memory_id: UUID | None = None
    status: str


class MemoryExtractionResponse(BaseModel):
    """Outcome summary of a controlled memory extraction run."""

    extracted_count: int
    skipped_duplicate_count: int
    blocked_sensitive_count: int
    blocked_untrusted_count: int
    candidates: list[MemoryExtractionCandidate] = Field(default_factory=list)


class MemorySettingsResponse(BaseModel):
    """Active Phase 11 memory settings merging Settings defaults and AppSetting overrides."""

    enabled: bool
    auto_extract_enabled: bool
    temporary_ttl_seconds: int = Field(..., ge=60, le=31_536_000)
    retention_days: int = Field(..., ge=1, le=3650)
    require_approval_for_persistent: bool
    max_context_items: int
    max_context_chars: int


class MemorySettingsUpdateRequest(BaseModel):
    """Update user-controlled memory settings stored in AppSetting."""

    enabled: bool | None = None
    auto_extract_enabled: bool | None = None
    temporary_ttl_seconds: int | None = Field(default=None, ge=60, le=31_536_000)
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    require_approval_for_persistent: bool | None = None


class MemoryStatisticsResponse(BaseModel):
    """Overview counters for the Memory workspace."""

    total_memories: int
    active_memories: int
    approved_memories: int
    pending_approval_memories: int
    archived_memories: int
    important_memories: int
    temporary_memories: int
    expiring_soon_memories: int
    user_preferences_count: int
    personal_context_count: int
    project_memories_count: int
    workflow_memories_count: int
    recent_access_events_count: int


class MemoryClearTemporaryResponse(BaseModel):
    """Result after clearing expired/temporary memories."""

    deleted_count: int


class MemoryClearAllRequest(BaseModel):
    """Explicit confirmation payload required to erase all stored memories."""

    confirm: bool = False
    confirmation_phrase: str = ""


class MemoryClearAllResponse(BaseModel):
    """Result of full memory wipe."""

    deleted_count: int


class MemoryDeleteResponse(BaseModel):
    """Confirmation payload after deleting a memory."""

    deleted: bool
    memory_id: UUID


class MemoryContextItem(BaseModel):
    """Single bounded memory fact injected strictly as data into AIOrchestrator."""

    memory_id: UUID
    category: MemoryCategory
    title: str
    content: str
    importance_score: float
    relevance_score: float
    source_type: MemorySourceType
    is_user_approved: bool


class MemoryContextPackage(BaseModel):
    """Bounded, untrusted-isolated memory package passed to AIOrchestrator."""

    memory_enabled: bool
    items: list[MemoryContextItem] = Field(default_factory=list)
    total_chars: int = 0
    truncated: bool = False
