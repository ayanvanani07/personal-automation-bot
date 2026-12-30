"""Controlled memory retriever merging SQLite prefiltering, expiration cleanup, and ranking."""

from sqlalchemy.orm import Session

from app.core.constants import (
    MemoryAccessType,
    MemoryCategory,
    OrchestrationIntent,
)
from app.events.event_types import EventType
from app.memory.memory_decay import purge_expired_memories
from app.memory.memory_events import MemoryEventPublisher
from app.memory.memory_ranker import MemoryRanker, ScoredMemory
from app.memory.memory_store import MemoryStore


class MemoryRetriever:
    """Retrieve active, non-expired, user-approved memories bounded by relevance and context limits."""

    def __init__(
        self,
        *,
        store: MemoryStore,
        ranker: MemoryRanker | None = None,
        events: MemoryEventPublisher | None = None,
    ) -> None:
        self._store = store
        self._ranker = ranker or MemoryRanker()
        self._events = events or MemoryEventPublisher()

    def retrieve(
        self,
        db: Session,
        *,
        query: str = "",
        category: MemoryCategory | None = None,
        intent: OrchestrationIntent | None = None,
        include_unapproved: bool = False,
        limit: int = 10,
        access_source: str = "api_search",
        record_access: bool = True,
        require_keyword_match_when_query_present: bool = False,
        include_preferences_on_keyword_search: bool = False,
    ) -> list[ScoredMemory]:
        """Purge expired records, rank active candidates, record non-content access logs, and return top items."""
        purge_expired_memories(db)

        categories = [category] if category is not None else None
        candidates = self._store.list_retrieval_candidates(
            db,
            categories=categories,
            include_unapproved=include_unapproved,
        )
        if not candidates:
            return []

        ranked = self._ranker.score_candidates(candidates, query=query, intent=intent)
        if require_keyword_match_when_query_present and query.strip():
            filtered = [
                item
                for item in ranked
                if item.matched_terms
                or (
                    include_preferences_on_keyword_search
                    and item.memory.category == MemoryCategory.USER_PREFERENCES.value
                )
            ]
            ranked = filtered

        selected = ranked[: max(1, limit)]
        if record_access and selected:
            for entry in selected:
                entry.memory.relevance_score = min(1.0, entry.score)
                self._store.record_access(
                    db,
                    entry.memory,
                    access_type=MemoryAccessType.RETRIEVE,
                    access_source=access_source,
                    commit=False,
                )
            db.commit()
            self._events.emit(
                EventType.MEMORY_RETRIEVED,
                extra={"count": len(selected), "source": access_source},
            )
        return selected
