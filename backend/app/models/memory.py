"""Persistent Memory and MemoryAccessLog ORM models (Phase 11)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import MemoryAccessType, MemorySourceType
from app.database.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin
from app.utils.datetime_utils import utc_now


class Memory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured user-controlled persistent or expiring memory record (never stores secrets)."""

    __tablename__ = "memories"
    __table_args__ = (
        CheckConstraint(
            "memory_type IN "
            "('explicit', 'extracted', 'preference', 'project', 'workflow', 'temporary', 'system')",
            name="memory_type_valid",
        ),
        CheckConstraint(
            "category IN "
            "('user_preferences', 'personal_context', 'project_memory', "
            "'workflow_memory', 'temporary_context', 'system_knowledge')",
            name="category_valid",
        ),
        CheckConstraint(
            "source_type IN "
            "('user_input', 'conversation', 'execution', 'workflow', 'system', 'integration')",
            name="source_type_valid",
        ),
        CheckConstraint(
            "confidence_score >= 0.0 AND confidence_score <= 1.0",
            name="confidence_range",
        ),
        CheckConstraint(
            "importance_score >= 0.0 AND importance_score <= 1.0",
            name="importance_range",
        ),
        CheckConstraint(
            "relevance_score >= 0.0 AND relevance_score <= 1.0",
            name="relevance_range",
        ),
        Index("ix_memories_active_category", "is_archived", "is_user_approved", "category"),
        Index("ix_memories_expires_at_archived", "expires_at", "is_archived"),
        Index("ix_memories_category_content_hash", "category", "content_hash"),
    )

    memory_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=MemorySourceType.USER_INPUT.value,
        index=True,
    )
    source_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    importance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    is_user_approved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    is_important: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, index=True)
    last_accessed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    access_logs: Mapped[list["MemoryAccessLog"]] = relationship(
        "MemoryAccessLog",
        back_populates="memory",
        cascade="all, delete-orphan",
        order_by="MemoryAccessLog.accessed_at.desc()",
    )


class MemoryAccessLog(UUIDPrimaryKeyMixin, Base):
    """Non-content audit trace recording read/retrieval/mutation events on a Memory."""

    __tablename__ = "memory_access_logs"
    __table_args__ = (
        CheckConstraint(
            "access_type IN "
            "('read', 'retrieve', 'create', 'update', 'archive', 'restore', 'delete', 'expire', 'extract')",
            name="access_type_valid",
        ),
        Index("ix_memory_access_logs_memory_time", "memory_id", "accessed_at"),
    )

    memory_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("memories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    access_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=MemoryAccessType.READ.value,
    )
    access_source: Mapped[str] = mapped_column(String(100), nullable=False)
    accessed_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
        index=True,
    )

    memory: Mapped["Memory"] = relationship("Memory", back_populates="access_logs")
