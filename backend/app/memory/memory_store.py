"""SQLAlchemy repository for Memory persistence, duplicate detection, and non-content access logs."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.constants import MemoryAccessType, MemoryCategory, MemoryErrorCode
from app.memory.exceptions import MemoryError
from app.models.memory import Memory, MemoryAccessLog
from app.utils.datetime_utils import utc_now


class MemoryStore:
    """Low-level database persistence layer for Memory and MemoryAccessLog."""

    def get_by_id(self, db: Session, memory_id: UUID, *, include_logs: bool = False) -> Memory:
        stmt = select(Memory).where(Memory.id == memory_id)
        if include_logs:
            stmt = stmt.options(selectinload(Memory.access_logs))
        row = db.scalar(stmt)
        if row is None:
            raise MemoryError(
                MemoryErrorCode.MEMORY_NOT_FOUND,
                f"Memory '{memory_id}' was not found.",
                details={"memory_id": str(memory_id)},
            )
        return row

    def find_duplicate(
        self,
        db: Session,
        *,
        category: MemoryCategory,
        content_hash: str,
        exclude_id: UUID | None = None,
    ) -> Memory | None:
        stmt = select(Memory).where(
            Memory.category == category.value,
            Memory.content_hash == content_hash,
        )
        if exclude_id is not None:
            stmt = stmt.where(Memory.id != exclude_id)
        return db.scalar(stmt.limit(1))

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
        now = utc_now()
        filters: list[Any] = [Memory.category != MemoryCategory.SYSTEM_KNOWLEDGE.value]
        if category is not None:
            filters.append(Memory.category == category.value)
        if approved is not None:
            filters.append(Memory.is_user_approved.is_(approved))
        if archived is not None:
            filters.append(Memory.is_archived.is_(archived))
        if important is not None:
            filters.append(Memory.is_important.is_(important))
        if not include_expired:
            filters.append(or_(Memory.expires_at.is_(None), Memory.expires_at > now))
        if query and query.strip():
            like = f"%{query.strip().lower()}%"
            filters.append(
                or_(
                    func.lower(Memory.title).like(like),
                    func.lower(Memory.normalized_content).like(like),
                )
            )

        total = int(db.scalar(select(func.count()).select_from(Memory).where(*filters)) or 0)
        rows = list(
            db.scalars(
                select(Memory)
                .where(*filters)
                .order_by(
                    Memory.is_important.desc(),
                    Memory.importance_score.desc(),
                    Memory.updated_at.desc(),
                )
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return rows, total

    def list_retrieval_candidates(
        self,
        db: Session,
        *,
        categories: list[MemoryCategory] | None = None,
        include_unapproved: bool = False,
        max_candidates: int = 120,
    ) -> list[Memory]:
        now = utc_now()
        filters: list[Any] = [
            Memory.category != MemoryCategory.SYSTEM_KNOWLEDGE.value,
            Memory.is_archived.is_(False),
            or_(Memory.expires_at.is_(None), Memory.expires_at > now),
        ]
        if not include_unapproved:
            filters.append(Memory.is_user_approved.is_(True))
        if categories:
            filters.append(Memory.category.in_([c.value for c in categories]))

        return list(
            db.scalars(
                select(Memory)
                .where(*filters)
                .order_by(
                    Memory.is_important.desc(),
                    Memory.importance_score.desc(),
                    Memory.updated_at.desc(),
                )
                .limit(max_candidates)
            ).all()
        )

    def create_memory(
        self,
        db: Session,
        *,
        memory_type: str,
        category: str,
        title: str,
        content: str,
        normalized_content: str,
        content_hash: str,
        source_type: str,
        source_reference: str | None,
        confidence_score: float,
        importance_score: float,
        is_user_approved: bool,
        is_important: bool,
        metadata_json: dict[str, Any],
        expires_at: datetime | None,
    ) -> Memory:
        row = Memory(
            memory_type=memory_type,
            category=category,
            title=title,
            content=content,
            normalized_content=normalized_content,
            content_hash=content_hash,
            source_type=source_type,
            source_reference=source_reference,
            confidence_score=confidence_score,
            importance_score=importance_score,
            relevance_score=importance_score,
            is_user_approved=is_user_approved,
            is_important=is_important,
            is_archived=False,
            metadata_json=metadata_json,
            expires_at=expires_at,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    def record_access(
        self,
        db: Session,
        memory: Memory,
        *,
        access_type: MemoryAccessType,
        access_source: str,
        update_last_accessed: bool = True,
        commit: bool = True,
    ) -> None:
        now = utc_now()
        if update_last_accessed:
            memory.last_accessed_at = now
        db.add(
            MemoryAccessLog(
                memory_id=memory.id,
                access_type=access_type.value,
                access_source=access_source[:100],
                accessed_at=now,
            )
        )
        if commit:
            db.commit()

    def delete_memory(self, db: Session, memory: Memory) -> UUID:
        """Delete memory permanently (CASCADE deletes associated access logs; zero retention)."""
        deleted_id = memory.id
        db.delete(memory)
        db.commit()
        return deleted_id

    def clear_temporary_memories(self, db: Session) -> int:
        ids = list(
            db.scalars(
                select(Memory.id).where(Memory.category == MemoryCategory.TEMPORARY_CONTEXT.value)
            ).all()
        )
        if not ids:
            return 0
        res = db.execute(delete(Memory).where(Memory.id.in_(ids)))
        db.commit()
        return int(res.rowcount or len(ids))

    def clear_all_memories(self, db: Session) -> int:
        total = int(db.scalar(select(func.count()).select_from(Memory)) or 0)
        if total == 0:
            return 0
        db.execute(delete(MemoryAccessLog))
        db.execute(delete(Memory))
        db.commit()
        return total

    def get_statistics(self, db: Session) -> dict[str, int]:
        now = utc_now()
        soon_cutoff = now + timedelta(hours=24)
        base_filter = Memory.category != MemoryCategory.SYSTEM_KNOWLEDGE.value
        rows = list(db.scalars(select(Memory).where(base_filter)).all())

        total = len(rows)
        archived = sum(1 for r in rows if r.is_archived)
        active = sum(
            1
            for r in rows
            if not r.is_archived and (r.expires_at is None or r.expires_at > now)
        )
        approved = sum(1 for r in rows if r.is_user_approved and not r.is_archived)
        pending = sum(1 for r in rows if not r.is_user_approved and not r.is_archived)
        important = sum(1 for r in rows if r.is_important and not r.is_archived)
        temporary = sum(
            1 for r in rows if r.category == MemoryCategory.TEMPORARY_CONTEXT.value and not r.is_archived
        )
        expiring_soon = sum(
            1
            for r in rows
            if not r.is_archived and r.expires_at is not None and now < r.expires_at <= soon_cutoff
        )

        recent_access_events = int(
            db.scalar(select(func.count()).select_from(MemoryAccessLog)) or 0
        )

        return {
            "total_memories": total,
            "active_memories": active,
            "approved_memories": approved,
            "pending_approval_memories": pending,
            "archived_memories": archived,
            "important_memories": important,
            "temporary_memories": temporary,
            "expiring_soon_memories": expiring_soon,
            "user_preferences_count": sum(
                1 for r in rows if r.category == MemoryCategory.USER_PREFERENCES.value and not r.is_archived
            ),
            "personal_context_count": sum(
                1 for r in rows if r.category == MemoryCategory.PERSONAL_CONTEXT.value and not r.is_archived
            ),
            "project_memories_count": sum(
                1 for r in rows if r.category == MemoryCategory.PROJECT_MEMORY.value and not r.is_archived
            ),
            "workflow_memories_count": sum(
                1 for r in rows if r.category == MemoryCategory.WORKFLOW_MEMORY.value and not r.is_archived
            ),
            "recent_access_events_count": recent_access_events,
        }
