"""Deterministic memory classification, metadata extraction, and importance scoring."""

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.constants import MemoryCategory, MemoryType

_WIN_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s\"'<>|]+|[A-Za-z]:/[^\s\"'<>|]+")
_TECH_STACK_KEYWORDS: tuple[str, ...] = (
    "python",
    "fastapi",
    "sqlalchemy",
    "alembic",
    "sqlite",
    "react",
    "typescript",
    "vite",
    "electron",
    "playwright",
    "ollama",
    "gemini",
    "github",
    "docker",
    "node",
)


@dataclass(frozen=True, slots=True)
class ClassifiedMemorySignal:
    """Structured classification output produced before validation & deduplication."""

    category: MemoryCategory
    memory_type: MemoryType
    title: str
    content: str
    confidence_score: float
    importance_score: float
    temporary: bool
    metadata: dict[str, Any] = field(default_factory=dict)


def extract_structured_hints(text: str) -> dict[str, Any]:
    """Extract safe structural tags (paths, tech keywords) for retrieval matching."""
    lowered = text.lower()
    paths = [m.group(0).rstrip(".,;:") for m in _WIN_PATH_RE.finditer(text)]
    tech = [kw for kw in _TECH_STACK_KEYWORDS if kw in lowered]
    hints: dict[str, Any] = {}
    if paths:
        hints["paths"] = list(dict.fromkeys(paths))[:5]
    if tech:
        hints["tech_stack"] = tech[:10]
    return hints


def default_memory_type_for_category(category: MemoryCategory) -> MemoryType:
    """Map MemoryCategory to default canonical MemoryType."""
    return {
        MemoryCategory.USER_PREFERENCES: MemoryType.PREFERENCE,
        MemoryCategory.PERSONAL_CONTEXT: MemoryType.EXTRACTED,
        MemoryCategory.PROJECT_MEMORY: MemoryType.PROJECT,
        MemoryCategory.WORKFLOW_MEMORY: MemoryType.WORKFLOW,
        MemoryCategory.TEMPORARY_CONTEXT: MemoryType.TEMPORARY,
        MemoryCategory.SYSTEM_KNOWLEDGE: MemoryType.SYSTEM,
    }[category]


class MemoryClassifier:
    """Classify candidate statements into structured Phase 11 memory categories."""

    _PREFERENCE_CUES = (
        "prefer",
        "always use",
        "default to",
        "don't notify",
        "confirmation",
        "concise",
        "verbose",
        "timezone",
    )
    _PROJECT_CUES = (
        "project",
        "workspace",
        "repository",
        "repo",
        "tech stack",
        "directory",
        "backend",
        "frontend",
        "codebase",
    )
    _WORKFLOW_CUES = (
        "workflow",
        "routine",
        "automation",
        "every morning",
        "sequence",
        "startup",
        "template",
    )
    _TEMP_CUES = (
        "today",
        "currently",
        "for now",
        "this session",
        "right now",
        "selected file",
        "working on",
    )

    def classify_text(self, text: str, *, default_title: str | None = None) -> ClassifiedMemorySignal | None:
        """Identify useful structured preference/project/workflow facts from a statement."""
        cleaned = " ".join(text.strip().split())
        if len(cleaned) < 12 or len(cleaned) > 1500:
            return None

        lowered = cleaned.lower()
        hints = extract_structured_hints(cleaned)

        # Avoid turning transient greetings/questions into persistent memories
        if lowered.endswith("?") and not any(cue in lowered for cue in self._PREFERENCE_CUES):
            return None

        if any(cue in lowered for cue in self._PREFERENCE_CUES):
            cat = MemoryCategory.USER_PREFERENCES
            mtype = MemoryType.PREFERENCE
            confidence = 0.85
            importance = 0.78
            temporary = False
            title = default_title or "User Preference"
        elif any(cue in lowered for cue in self._PROJECT_CUES) or "paths" in hints or "tech_stack" in hints:
            cat = MemoryCategory.PROJECT_MEMORY
            mtype = MemoryType.PROJECT
            confidence = 0.82
            importance = 0.75
            temporary = False
            title = default_title or "Project Context"
        elif any(cue in lowered for cue in self._WORKFLOW_CUES):
            cat = MemoryCategory.WORKFLOW_MEMORY
            mtype = MemoryType.WORKFLOW
            confidence = 0.78
            importance = 0.72
            temporary = False
            title = default_title or "Workflow Preference"
        elif any(cue in lowered for cue in self._TEMP_CUES):
            cat = MemoryCategory.TEMPORARY_CONTEXT
            mtype = MemoryType.TEMPORARY
            confidence = 0.7
            importance = 0.4
            temporary = True
            title = default_title or "Temporary Session Context"
        else:
            return None

        return ClassifiedMemorySignal(
            category=cat,
            memory_type=mtype,
            title=title[:200],
            content=cleaned,
            confidence_score=confidence,
            importance_score=importance,
            temporary=temporary,
            metadata=hints,
        )
