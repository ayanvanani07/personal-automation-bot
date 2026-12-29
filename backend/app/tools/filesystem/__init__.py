"""Filesystem automation tools (Phase 3) with shared path confinement."""

from pathlib import Path

from app.core.exceptions import DomainValidationError, PermissionDeniedError
from app.core.security import (
    is_path_within_roots,
    is_protected_path,
    resolve_candidate_path,
)


def resolve_confined_path(
    raw_path: str | Path,
    allowed_roots: tuple[Path, ...],
) -> Path:
    """Resolve raw_path relative to the primary root and enforce workspace boundaries."""
    if not str(raw_path).strip():
        raise DomainValidationError("Filesystem path cannot be empty.")
    if not allowed_roots:
        raise PermissionDeniedError("No allowed filesystem root directories are configured.")

    resolved = resolve_candidate_path(raw_path, allowed_roots[0])
    if is_protected_path(resolved):
        raise PermissionDeniedError(
            f"Access to protected path '{resolved.name}' is denied.",
            details={"path": str(raw_path)},
        )
    if not is_path_within_roots(resolved, allowed_roots):
        raise PermissionDeniedError(
            "Requested path is outside allowed filesystem roots.",
            details={"path": str(raw_path)},
        )
    return resolved
