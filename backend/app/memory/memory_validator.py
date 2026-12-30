"""Validation, canonical normalization, and deduplication fingerprinting for memories."""

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from app.core.constants import (
    MemoryCategory,
    MemoryErrorCode,
    MemorySourceType,
    MemoryType,
)
from app.core.security import sanitize_payload_for_audit
from app.memory.exceptions import MemoryError
from app.memory.memory_classifier import (
    default_memory_type_for_category,
    extract_structured_hints,
)
from app.memory.memory_policy import (
    MAX_MEMORY_CONTENT_CHARS,
    MAX_MEMORY_TITLE_CHARS,
    MemoryPolicyDecision,
    MemoryPolicyEngine,
    contains_sensitive_secret,
    sanitize_memory_text,
)

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_memory_content(text: str) -> str:
    """Produce canonical lowercase whitespace-normalized string for deduplication and matching."""
    return _WHITESPACE_RE.sub(" ", text.strip().lower())


def compute_content_hash(category: MemoryCategory, normalized_content: str) -> str:
    """Return deterministic SHA-256 hex digest scoped by category + normalized content."""
    payload = f"{category.value}::{normalized_content}".encode()
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class ValidatedMemoryPayload:
    """Validated and policy-checked memory creation/update payload."""

    category: MemoryCategory
    memory_type: MemoryType
    title: str
    content: str
    normalized_content: str
    content_hash: str
    source_type: MemorySourceType
    source_reference: str | None
    importance_score: float
    confidence_score: float
    is_important: bool
    metadata: dict[str, Any]
    policy_decision: MemoryPolicyDecision


class MemoryValidator:
    """Validate structure, normalization, secret safety, and policy rules for memories."""

    def __init__(self, policy_engine: MemoryPolicyEngine | None = None) -> None:
        self._policy = policy_engine or MemoryPolicyEngine()

    def validate_create(
        self,
        *,
        category: MemoryCategory,
        memory_type: MemoryType | None,
        title: str,
        content: str,
        source_type: MemorySourceType,
        source_reference: str | None,
        importance_score: float,
        confidence_score: float,
        is_important: bool,
        explicit_approval: bool | None,
        require_approval_for_persistent: bool,
        metadata: dict[str, Any] | None,
        is_automatic_extraction: bool = False,
    ) -> ValidatedMemoryPayload:
        safe_title = sanitize_memory_text(title, max_chars=MAX_MEMORY_TITLE_CHARS)
        safe_content = sanitize_memory_text(content, max_chars=MAX_MEMORY_CONTENT_CHARS)
        if not safe_title or not safe_content:
            raise MemoryError(
                MemoryErrorCode.INVALID_MEMORY_CATEGORY,
                "Memory title and content must be non-empty.",
            )

        decision = self._policy.evaluate_write(
            category=category,
            source_type=source_type,
            title=safe_title,
            content=safe_content,
            explicit_approval=explicit_approval,
            require_approval_for_persistent=require_approval_for_persistent,
            is_automatic_extraction=is_automatic_extraction,
        )

        effective_type = memory_type or default_memory_type_for_category(category)
        if category == MemoryCategory.TEMPORARY_CONTEXT:
            effective_type = MemoryType.TEMPORARY

        normalized = normalize_memory_content(safe_content)
        content_hash = compute_content_hash(category, normalized)

        raw_meta = sanitize_payload_for_audit(metadata or {})
        merged_meta = dict(raw_meta) if isinstance(raw_meta, dict) else {}
        hints = extract_structured_hints(f"{safe_title} {safe_content}")
        for key, value in hints.items():
            merged_meta.setdefault(key, value)

        safe_ref = (
            sanitize_memory_text(source_reference, max_chars=255)
            if source_reference and source_reference.strip()
            else None
        )
        effective_importance = round(max(0.0, min(1.0, float(importance_score))), 3)
        if is_important and effective_importance < 0.85:
            effective_importance = 0.85

        return ValidatedMemoryPayload(
            category=category,
            memory_type=effective_type,
            title=safe_title,
            content=safe_content,
            normalized_content=normalized,
            content_hash=content_hash,
            source_type=source_type,
            source_reference=safe_ref,
            importance_score=effective_importance,
            confidence_score=round(max(0.0, min(1.0, float(confidence_score))), 3),
            is_important=bool(is_important),
            metadata=merged_meta,
            policy_decision=decision,
        )

    def validate_update_fields(
        self,
        *,
        category: MemoryCategory,
        title: str,
        content: str,
    ) -> tuple[str, str, str, str]:
        safe_title = sanitize_memory_text(title, max_chars=MAX_MEMORY_TITLE_CHARS)
        safe_content = sanitize_memory_text(content, max_chars=MAX_MEMORY_CONTENT_CHARS)
        if not safe_title or not safe_content:
            raise MemoryError(
                MemoryErrorCode.INVALID_MEMORY_CATEGORY,
                "Updated memory title and content cannot be blank.",
            )
        secret_match = contains_sensitive_secret(f"{safe_title}\n{safe_content}")
        if secret_match is not None:
            raise MemoryError(
                MemoryErrorCode.SENSITIVE_CONTENT_BLOCKED,
                f"Blocked sensitive memory content ({secret_match}).",
                details={"matched_rule": secret_match},
            )
        normalized = normalize_memory_content(safe_content)
        return safe_title, safe_content, normalized, compute_content_hash(category, normalized)
