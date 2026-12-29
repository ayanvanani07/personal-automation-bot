"""Execution context passed to automation tools."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ToolContext:
    """Scoped runtime context and safety boundaries for tool execution."""

    allowed_roots: tuple[Path, ...]
    task_id: UUID | None = None
    task_step_id: UUID | None = None
    approval_id: UUID | None = None
    dry_run: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
