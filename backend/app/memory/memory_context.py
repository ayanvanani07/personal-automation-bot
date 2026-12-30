"""Bounded, prompt-injection-isolated memory context formatter for AIOrchestrator."""

from sqlalchemy.orm import Session

from app.core.constants import MemoryCategory, MemorySourceType, OrchestrationIntent
from app.memory.memory_policy import contains_sensitive_secret, sanitize_memory_text
from app.memory.memory_retriever import MemoryRetriever
from app.memory.schemas import MemoryContextItem, MemoryContextPackage


class MemoryContextBuilder:
    """Assemble strict bounded MemoryContextPackage without ever leaking unapproved or secret items."""

    def __init__(self, retriever: MemoryRetriever) -> None:
        self._retriever = retriever

    def build_context_package(
        self,
        db: Session,
        *,
        memory_enabled: bool,
        query: str,
        intent: OrchestrationIntent | None = None,
        max_items: int = 6,
        max_chars: int = 2400,
    ) -> MemoryContextPackage:
        if not memory_enabled:
            return MemoryContextPackage(memory_enabled=False, items=[], total_chars=0, truncated=False)

        scored_items = self._retriever.retrieve(
            db,
            query=query,
            intent=intent,
            include_unapproved=False,
            limit=max(1, max_items * 2),
            access_source="ai_orchestration",
            record_access=True,
            require_keyword_match_when_query_present=False,
        )

        items: list[MemoryContextItem] = []
        used_chars = 0
        truncated = False

        for entry in scored_items:
            mem = entry.memory
            if not mem.is_user_approved or mem.is_archived:
                continue
            if contains_sensitive_secret(f"{mem.title}\n{mem.content}") is not None:
                continue

            safe_title = sanitize_memory_text(mem.title, max_chars=160)
            safe_content = sanitize_memory_text(mem.content, max_chars=500)
            item_chars = len(safe_title) + len(safe_content)
            if len(items) >= max_items or (items and used_chars + item_chars > max_chars):
                truncated = True
                break

            used_chars += item_chars
            items.append(
                MemoryContextItem(
                    memory_id=mem.id,
                    category=MemoryCategory(mem.category),
                    title=safe_title,
                    content=safe_content,
                    importance_score=mem.importance_score,
                    relevance_score=min(1.0, entry.score),
                    source_type=MemorySourceType(mem.source_type),
                    is_user_approved=mem.is_user_approved,
                )
            )

        return MemoryContextPackage(
            memory_enabled=True,
            items=items,
            total_chars=used_chars,
            truncated=truncated,
        )
