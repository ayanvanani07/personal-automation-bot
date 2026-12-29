"""Filesystem automation tools (Phase 3) with shared path confinement."""

from pathlib import Path

from app.core.exceptions import DomainValidationError, PermissionDeniedError
from app.core.security import (
    has_unsafe_path_syntax,
    is_path_within_roots,
    is_protected_mutation_path,
    is_protected_path,
    resolve_candidate_path,
)


def resolve_confined_path(
    raw_path: str | Path,
    allowed_roots: tuple[Path, ...],
    *,
    for_mutation: bool = False,
) -> Path:
    """Resolve raw_path relative to the primary root and enforce workspace boundaries."""
    raw_str = str(raw_path)
    if not raw_str.strip():
        raise DomainValidationError("Filesystem path cannot be empty.")
    if has_unsafe_path_syntax(raw_str):
        raise PermissionDeniedError(
            "Unsafe path syntax or reserved device name is denied.",
            details={"path": raw_str},
        )
    if not allowed_roots:
        raise PermissionDeniedError("No allowed filesystem root directories are configured.")

    resolved = resolve_candidate_path(raw_str, allowed_roots[0])
    if is_protected_path(resolved) or (for_mutation and is_protected_mutation_path(resolved)):
        raise PermissionDeniedError(
            f"Access to protected path '{resolved.name}' is denied.",
            details={"path": raw_str},
        )
    if not is_path_within_roots(resolved, allowed_roots):
        raise PermissionDeniedError(
            "Requested path is outside allowed filesystem roots.",
            details={"path": raw_str},
        )
    return resolved
