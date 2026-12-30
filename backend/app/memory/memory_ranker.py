"""Deterministic SQLite-compatible relevance, recency, importance, and intent ranking."""

import re
from dataclasses import dataclass

from app.core.constants import MemoryCategory, OrchestrationIntent
from app.memory.memory_decay import compute_recency_weight
from app.models.memory import Memory

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_.-]{2,}")

_INTENT_CATEGORY_PRIORITIES: dict[OrchestrationIntent, tuple[MemoryCategory, ...]] = {
    OrchestrationIntent.OPEN_APPLICATION: (
        MemoryCategory.PROJECT_MEMORY,
        MemoryCategory.WORKFLOW_MEMORY,
        MemoryCategory.PERSONAL_CONTEXT,
        MemoryCategory.USER_PREFERENCES,
    ),
    OrchestrationIntent.FILE_OPERATION: (
        MemoryCategory.PROJECT_MEMORY,
        MemoryCategory.TEMPORARY_CONTEXT,
        MemoryCategory.USER_PREFERENCES,
    ),
    OrchestrationIntent.DIRECTORY_OPERATION: (
        MemoryCategory.PROJECT_MEMORY,
        MemoryCategory.PERSONAL_CONTEXT,
        MemoryCategory.USER_PREFERENCES,
    ),
    OrchestrationIntent.WORKFLOW_REQUEST: (
        MemoryCategory.WORKFLOW_MEMORY,
        MemoryCategory.PROJECT_MEMORY,
        MemoryCategory.USER_PREFERENCES,
    ),
    OrchestrationIntent.MULTI_STEP_TASK: (
        MemoryCategory.PROJECT_MEMORY,
        MemoryCategory.WORKFLOW_MEMORY,
        MemoryCategory.USER_PREFERENCES,
    ),
    OrchestrationIntent.EMAIL_TASK: (
        MemoryCategory.USER_PREFERENCES,
        MemoryCategory.WORKFLOW_MEMORY,
        MemoryCategory.PERSONAL_CONTEXT,
    ),
    OrchestrationIntent.CALENDAR_TASK: (
        MemoryCategory.USER_PREFERENCES,
        MemoryCategory.WORKFLOW_MEMORY,
        MemoryCategory.TEMPORARY_CONTEXT,
    ),
    OrchestrationIntent.GITHUB_TASK: (
        MemoryCategory.PROJECT_MEMORY,
        MemoryCategory.WORKFLOW_MEMORY,
        MemoryCategory.USER_PREFERENCES,
    ),
}


def tokenize_query(query: str) -> list[str]:
    """Extract normalized alphanumeric search terms preserving order without duplicates."""
    tokens = [m.group(0).lower() for m in _TOKEN_RE.finditer(query)]
    return list(dict.fromkeys(tokens))[:24]


@dataclass(frozen=True, slots=True)
class ScoredMemory:
    """Memory ranked for search or AI context injection."""

    memory: Memory
    score: float
    matched_terms: list[str]


class MemoryRanker:
    """Score active memories across keyword overlap, importance, confidence, recency, and intent."""

    def score_candidates(
        self,
        candidates: list[Memory],
        *,
        query: str = "",
        intent: OrchestrationIntent | None = None,
    ) -> list[ScoredMemory]:
        query_tokens = tokenize_query(query)
        priority_cats = (
            _INTENT_CATEGORY_PRIORITIES.get(intent, ())
            if intent is not None
            else ()
        )
        scored: list[ScoredMemory] = []

        for mem in candidates:
            haystack_title = mem.title.lower()
            haystack_body = mem.normalized_content.lower()
            meta_str = str(mem.metadata_json or {}).lower()
            matched_terms: list[str] = []

            if query_tokens:
                term_hits = 0.0
                for term in query_tokens:
                    if term in haystack_title:
                        term_hits += 1.25
                        matched_terms.append(term)
                    elif term in haystack_body or term in meta_str:
                        term_hits += 1.0
                        matched_terms.append(term)
                keyword_score = min(1.0, term_hits / max(1, len(query_tokens)))
            else:
                keyword_score = 0.25

            importance = min(1.0, float(mem.importance_score) + (0.2 if mem.is_important else 0.0))
            confidence = max(0.0, min(1.0, float(mem.confidence_score)))
            recency = compute_recency_weight(mem.updated_at)

            cat_enum = MemoryCategory(mem.category)
            if cat_enum == MemoryCategory.USER_PREFERENCES:
                category_boost = 0.12
            elif cat_enum in priority_cats:
                idx = priority_cats.index(cat_enum)
                category_boost = max(0.06, 0.18 - idx * 0.04)
            else:
                category_boost = 0.0

            # Total score weighted toward keyword fit + importance + recency + confidence
            if query_tokens:
                final_score = (
                    0.48 * keyword_score
                    + 0.24 * importance
                    + 0.14 * recency
                    + 0.08 * confidence
                    + category_boost
                )
            else:
                final_score = (
                    0.42 * importance
                    + 0.26 * recency
                    + 0.18 * confidence
                    + category_boost
                )

            scored.append(
                ScoredMemory(
                    memory=mem,
                    score=round(min(2.0, final_score), 4),
                    matched_terms=matched_terms,
                )
            )

        scored.sort(
            key=lambda item: (
                item.score,
                item.memory.is_important,
                item.memory.importance_score,
                item.memory.updated_at,
            ),
            reverse=True,
        )
        return scored
