"""Core security utilities for path confinement and audit payload sanitization."""

import re
from pathlib import Path
from typing import Any

from app.core.constants import SENSITIVE_KEY_MARKERS

_PROTECTED_PATH_SEGMENTS: tuple[str, ...] = (
    ".git",
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".venv",
    "node_modules",
    "database",
)

_PROTECTED_MUTATION_SEGMENTS: tuple[str, ...] = ("logs",)

_PROTECTED_FILENAMES: tuple[str, ...] = (
    ".env",
    ".env.local",
    "credentials.vault",
    "credentials.json",
    "token.json",
)

_PROTECTED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".vault",
        ".db",
        ".db-wal",
        ".db-shm",
        ".sqlite",
        ".sqlite3",
    }
)

_PROTECTED_SYSTEM_PREFIXES_WIN: tuple[str, ...] = (
    "c:\\windows",
    "c:\\program files",
    "c:\\program files (x86)",
    "c:\\programdata",
)

_WIN_RESERVED_DEVICE_STEMS: frozenset[str] = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)

_DRIVE_PREFIX_RE = re.compile(r"^[a-zA-Z]:[\\/]")


def is_sensitive_key(key: str) -> bool:
    """Return True if a key name looks like a password, token, API key, or secret."""
    lowered = key.strip().lower()
    return any(marker in lowered for marker in SENSITIVE_KEY_MARKERS)


_PROMPT_DELIMITER_TAG_RE = re.compile(
    r"</?(?:conversation_history_data|collected_parameters_data|tool_catalog_data|"
    r"intent_classification_data|user_request_data|available_tools_summary|"
    r"memory_context_data|workflow_context_data|system|assistant|developer)\b[^>]*>",
    re.IGNORECASE,
)


def strip_prompt_delimiter_tags(raw_text: str) -> str:
    """Neutralize fake XML prompt boundary tags inside untrusted text."""
    return _PROMPT_DELIMITER_TAG_RE.sub("[escaped-tag]", raw_text)


def sanitize_payload_for_audit(payload: Any) -> Any:
    """Recursively mask sensitive keys before storing execution audit metadata."""
    if isinstance(payload, dict):
        sanitized: dict[str, Any] = {}
        for k, v in payload.items():
            key_str = str(k)
            if is_sensitive_key(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = sanitize_payload_for_audit(v)
        return sanitized
    if isinstance(payload, list):
        return [sanitize_payload_for_audit(item) for item in payload]
    return payload


def has_unsafe_path_syntax(raw_path: str) -> bool:
    """Detect null bytes, UNC/device paths, NTFS alternate data streams, or reserved device names."""
    if "\x00" in raw_path:
        return True
    stripped = raw_path.strip()
    if not stripped:
        return True
    if stripped.startswith(("\\\\", "//")):
        return True

    remainder = stripped[2:] if _DRIVE_PREFIX_RE.match(stripped) else stripped
    if ":" in remainder:
        return True

    for segment in re.split(r"[\\/]+", remainder):
        if not segment:
            continue
        stem = segment.split(".")[0].lower()
        if stem in _WIN_RESERVED_DEVICE_STEMS:
            return True
    return False


def resolve_candidate_path(raw_path: str | Path, base_dir: Path | None = None) -> Path:
    """Resolve a path relative to base_dir when not absolute."""
    path = Path(raw_path).expanduser()
    if not path.is_absolute() and base_dir is not None:
        path = base_dir / path
    return path.resolve()


def is_protected_path(path: Path) -> bool:
    """Return True if path targets OS system folders, credentials, DBs, or repo secrets."""
    resolved = path.resolve()
    parts_lower = [part.lower() for part in resolved.parts]

    if any(seg in parts_lower for seg in _PROTECTED_PATH_SEGMENTS):
        return True
    if resolved.name.lower() in _PROTECTED_FILENAMES:
        return True
    if resolved.suffix.lower() in _PROTECTED_EXTENSIONS:
        return True

    full_lower = str(resolved).lower()
    return any(
        full_lower == prefix or full_lower.startswith(f"{prefix}\\")
        for prefix in _PROTECTED_SYSTEM_PREFIXES_WIN
    )


def is_protected_mutation_path(path: Path) -> bool:
    """Return True if path cannot be modified or deleted by filesystem tools (e.g. audit logs)."""
    if is_protected_path(path):
        return True
    resolved = path.resolve()
    parts_lower = [part.lower() for part in resolved.parts]
    if any(seg in parts_lower for seg in _PROTECTED_MUTATION_SEGMENTS):
        return True
    return resolved.suffix.lower() == ".log"


def is_path_within_roots(path: Path, allowed_roots: tuple[Path, ...] | list[Path]) -> bool:
    """Return True if resolved path resides inside at least one allowed root directory."""
    if not allowed_roots:
        return False
    resolved = path.resolve()
    for root in allowed_roots:
        resolved_root = root.resolve()
        try:
            resolved.relative_to(resolved_root)
            return True
        except ValueError:
            continue
    return False
