"""Security and privacy policies governing memory storage, sensitivity, and trust boundaries."""

import re
from dataclasses import dataclass

from app.core.constants import (
    MemoryCategory,
    MemoryErrorCode,
    MemorySourceType,
)
from app.core.security import strip_prompt_delimiter_tags
from app.memory.exceptions import MemoryError

MAX_MEMORY_TITLE_CHARS = 200
MAX_MEMORY_CONTENT_CHARS = 2000

_SENSITIVE_VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI-style secret key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
    ("GitHub personal access token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("Private key PEM block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("Bearer authorization header", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._-]{16,}\b")),
    ("JWT token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{8,}\b")),
    (
        "Credential assignment",
        re.compile(
            r"(?i)\b(?:password|passwd|secret|client_secret|refresh_token|access_token|api_key|apikey|pin|otp|cvv)\s*[:=]\s*['\"]?[^\s'\";,]{4,}"
        ),
    ),
)

_HIGH_SENSITIVITY_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Payment card digits", re.compile(r"\b(?:\d[ -]*?){13,19}\b")),
    ("Government SSN pattern", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
)


@dataclass(frozen=True, slots=True)
class MemoryPolicyDecision:
    """Authoritative policy result for storing or extracting a memory candidate."""

    allowed: bool
    is_user_approved: bool
    requires_user_approval: bool
    reason: str


def contains_sensitive_secret(text: str) -> str | None:
    """Return descriptive label if text contains secret credentials or high-risk PII."""
    for label, pattern in _SENSITIVE_VALUE_PATTERNS:
        if pattern.search(text):
            return label
    for label, pattern in _HIGH_SENSITIVITY_PII_PATTERNS:
        if pattern.search(text):
            return label
    return None


def sanitize_memory_text(raw_text: str, *, max_chars: int = MAX_MEMORY_CONTENT_CHARS) -> str:
    """Strip prompt delimiter injections and enforce size limits without hiding literal user data."""
    cleaned = strip_prompt_delimiter_tags(" ".join(raw_text.strip().splitlines())).strip()
    if len(cleaned) > max_chars:
        cleaned = f"{cleaned[: max_chars - 3]}..."
    return cleaned


class MemoryPolicyEngine:
    """Enforce zero-secret storage, untrusted source isolation, and user-approval requirements."""

    def evaluate_write(
        self,
        *,
        category: MemoryCategory,
        source_type: MemorySourceType,
        title: str,
        content: str,
        explicit_approval: bool | None,
        require_approval_for_persistent: bool,
        is_automatic_extraction: bool = False,
    ) -> MemoryPolicyDecision:
        """Validate security and trust policy before creating or modifying a memory."""
        if category == MemoryCategory.SYSTEM_KNOWLEDGE and source_type != MemorySourceType.SYSTEM:
            raise MemoryError(
                MemoryErrorCode.INVALID_MEMORY_CATEGORY,
                "System knowledge must remain separate from personal/user memories.",
                details={"category": category.value},
            )

        secret_match = contains_sensitive_secret(f"{title}\n{content}")
        if secret_match is not None:
            raise MemoryError(
                MemoryErrorCode.SENSITIVE_CONTENT_BLOCKED,
                f"Blocked sensitive memory content ({secret_match}). Store credentials strictly in the DPAPI vault.",
                details={"matched_rule": secret_match},
            )

        if source_type == MemorySourceType.INTEGRATION and is_automatic_extraction:
            raise MemoryError(
                MemoryErrorCode.MEMORY_POLICY_DENIED,
                "Untrusted external integration data (email/calendar/GitHub) cannot automatically create persistent memories.",
                details={"source_type": source_type.value},
            )

        # Untrusted external data saved manually by a user still mandates explicit confirmation
        if source_type == MemorySourceType.INTEGRATION:
            approved = bool(explicit_approval) and not is_automatic_extraction
            return MemoryPolicyDecision(
                allowed=True,
                is_user_approved=approved,
                requires_user_approval=not approved,
                reason="External integration data requires explicit user approval before use.",
            )

        if category == MemoryCategory.TEMPORARY_CONTEXT:
            # Temporary context is short-lived and automatically expires unless explicitly rejected
            approved = True if explicit_approval is None else bool(explicit_approval)
            return MemoryPolicyDecision(
                allowed=True,
                is_user_approved=approved,
                requires_user_approval=False,
                reason="Temporary context permitted with automatic expiration.",
            )

        if not is_automatic_extraction and source_type == MemorySourceType.USER_INPUT:
            approved = True if explicit_approval is None else bool(explicit_approval)
            return MemoryPolicyDecision(
                allowed=True,
                is_user_approved=approved,
                requires_user_approval=not approved,
                reason="Explicitly submitted user memory.",
            )

        # Automatic extraction for persistent categories requires explicit user approval when enabled
        if is_automatic_extraction and require_approval_for_persistent:
            approved = False
            return MemoryPolicyDecision(
                allowed=True,
                is_user_approved=approved,
                requires_user_approval=True,
                reason="Extracted persistent memory held pending explicit user approval.",
            )

        approved = bool(explicit_approval) if explicit_approval is not None else not require_approval_for_persistent
        return MemoryPolicyDecision(
            allowed=True,
            is_user_approved=approved,
            requires_user_approval=not approved,
            reason="Memory policy evaluation passed.",
        )
